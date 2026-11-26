"""AMDL download orchestration using the Gamdl 4 embedding API."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
from contextlib import AsyncExitStack
from dataclasses import replace
from pathlib import Path
from typing import Callable, TypedDict

import httpx
from gamdl.api import AppleMusicApi, WrapperApi
from gamdl.download import MediaStatus, PlaylistTags, TagResolver, Tags
from gamdl.download.publication import publish_bytes
from gamdl.drm import Drm
from gamdl.media import DEFAULT_AUTO_SELECT, MediaResolver, MusicVideo, SelectionKind, Song

from amdl.enums import CoverFormat, DownloadMode, MusicVideoCodec, SongCodec, SyncedLyricsFormat, UploadedVideoQuality
from amdl.existing_library import ExistingLibrary, write_existing_playlist_entry
from amdl.output_layout import LayoutDownloader, OutputLayout, OutputNames, OutputPathFormatter

LogCallback = Callable[[str], None]


class PlaylistParseProgress(TypedDict):
    completed: int
    total: int | None
    current_title: str


ParseProgressCallback = Callable[[PlaylistParseProgress | None], object]


class _CallbackHandler(logging.Handler):
    def __init__(self, cb: LogCallback) -> None:
        super().__init__(logging.DEBUG)
        self.cb = cb
    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.cb(self.format(record))
        except Exception:
            self.handleError(record)

def _get_logger(name: str, level: str, cb: LogCallback | None) -> logging.Logger:
    log = logging.Logger(name, level)
    h = _CallbackHandler(cb) if cb else logging.StreamHandler(sys.stdout)
    h.setFormatter(logging.Formatter("%(message)s" if cb else "[%(levelname)s] %(message)s"))
    log.addHandler(h)
    return log


_DURATION_TOLERANCE_SECONDS = 2.0


def _expected_duration_seconds(media_metadata: object) -> float | None:
    """Extract Apple Music's catalog duration without trusting other fields."""
    if not isinstance(media_metadata, dict):
        return None
    attributes = media_metadata.get("attributes")
    if not isinstance(attributes, dict):
        return None
    value = attributes.get("durationInMillis")
    try:
        duration = float(value) / 1000.0
    except (TypeError, ValueError):
        return None
    return duration if duration > 0 else None


def _probe_media_duration(path: str | Path, ffprobe_path: str) -> float | None:
    """Read the audio stream duration, falling back to container duration."""
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0  # type: ignore[attr-defined]
    try:
        result = subprocess.run(
            [
                ffprobe_path,
                "-v", "error",
                "-select_streams", "a:0",
                "-show_entries", "stream=duration:format=duration",
                "-of", "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            creationflags=creationflags,
        )
        if result.returncode != 0:
            return None
        probe = json.loads(result.stdout)
        values = [
            stream.get("duration")
            for stream in probe.get("streams", [])
            if isinstance(stream, dict)
        ]
        values.append(probe.get("format", {}).get("duration"))
        duration = next(
            (float(value) for value in values if value not in (None, "N/A")),
            None,
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError, subprocess.SubprocessError):
        return None
    return duration if duration is not None and duration > 0 else None


class _IncompleteMediaError(RuntimeError):
    pass


def _validate_media_duration(
    path: str | Path,
    expected_seconds: float | None,
    ffprobe_path: str,
    log: logging.Logger,
    *,
    remove_invalid: bool = True,
) -> None:
    """Reject a staged file when its actual duration is clearly too short."""
    if expected_seconds is None:
        return

    actual_seconds = _probe_media_duration(path, ffprobe_path)
    if actual_seconds is None:
        raise RuntimeError(
            f'could not verify duration for "{Path(path).name}": '
            f"ffprobe ({ffprobe_path}) is unavailable or the file is unreadable"
        )

    difference = actual_seconds - expected_seconds
    if abs(difference) > _DURATION_TOLERANCE_SECONDS:
        if remove_invalid:
            Path(path).unlink(missing_ok=True)
        raise _IncompleteMediaError(
            f'incomplete media detected for "{Path(path).name}": '
            f"actual {actual_seconds:.3f}s, expected {expected_seconds:.3f}s "
            f"(difference {difference:+.3f}s, tolerance {_DURATION_TOLERANCE_SECONDS:.1f}s)"
        )

    log.info('Duration verified "%s": %.3fs (expected %.3fs)', Path(path).name, actual_seconds, expected_seconds)


def _resolve_ffprobe(ffmpeg_path: str) -> str:
    """Prefer ffprobe next to the configured ffmpeg, then use standard lookup."""
    from amdl.dependency_manager import find_binary

    ffmpeg = Path(ffmpeg_path)
    if ffmpeg.name.lower() in {"ffmpeg", "ffmpeg.exe"}:
        sibling = ffmpeg.with_name("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
        if sibling.exists():
            return str(sibling)
    return find_binary("ffprobe") or "ffprobe"


class _VerifiedDownloader(LayoutDownloader):
    """Check staged media before Gamdl atomically publishes it."""

    def __init__(self, *, ffprobe: str, log: logging.Logger, **options):
        super().__init__(**options)
        self.ffprobe = ffprobe
        self.log = log

    async def _prepare_file(self, media, directory, **options):
        prepared = await super()._prepare_file(media, directory, **options)
        metadata = await media.get_metadata()
        await asyncio.to_thread(
            _validate_media_duration, prepared.path, _expected_duration_seconds(metadata),
            self.ffprobe, self.log,
        )
        return prepared


async def _notify(callback, *args):
    if callback is not None:
        result = callback(*args)
        if asyncio.iscoroutine(result):
            await result


async def _playlist_track_count(api, playlist, log):
    try:
        if playlist.is_library:
            response = await api.get_library_playlist(playlist.id, include="catalog", limit=1)
        else:
            response = await api.get_playlist(playlist.id, limit_tracks=1)
        resource = response["data"][0]
        attrs = resource.get("attributes", {})
        tracks = (resource.get("relationships", {}).get("tracks") or {}).get("meta", {})
        count = attrs.get("trackCount") or tracks.get("total")
        return count if type(count) is int and count > 0 else None
    except Exception as error:
        log.debug("Playlist size unavailable: %s", error)
        return None


async def _discover_tracks(resolver, urls, *, log, progress):
    tracks = []
    failures = 0
    for url in urls:
        found = 0
        expected = None
        title = ""
        await _notify(progress, {"completed": 0, "total": None, "current_title": title})
        log.info('Parsing "%s"', url)
        try:
            async for media in resolver.from_url(url):
                found += 1
                source = media.source
                if found == 1 and source and source.kind == SelectionKind.PLAYLIST_TRACKS:
                    expected = await _playlist_track_count(resolver.api, source.playlist, log)
                try:
                    metadata = await media.get_metadata()
                except Exception as error:
                    failures += 1
                    title = media.id
                    log.error("Could not resolve track %s: %s", media.id, error)
                else:
                    title = metadata.get("attributes", {}).get("name") or media.id
                    tracks.append((media, metadata, title))
                await _notify(progress, {"completed": found, "total": expected, "current_title": title})
        except Exception as error:
            failures += 1
            log.error('Failed to parse "%s": %s', url, error)
        else:
            if not found:
                failures += 1
                log.error('No downloadable tracks found for "%s"', url)
            elif expected is not None and found < expected:
                failures += 1
                log.error("Incomplete playlist: loaded %d of %d tracks", found, expected)
            final_total = max(found, expected or 0)
            await _notify(progress, {"completed": found, "total": final_total, "current_title": title})
        finally:
            await _notify(progress, None)
    return tracks, failures


def _catalog_tags(media, metadata):
    attrs = metadata.get("attributes", {})
    return Tags(
        title=attrs.get("name") or media.id,
        artist=attrs.get("artistName"),
        album=attrs.get("albumName"),
        album_artist=attrs.get("albumArtistName") or attrs.get("artistName"),
        title_id=int(media.id) if media.id.isdecimal() else None,
        track_number=attrs.get("trackNumber") or 1,
        disc_number=attrs.get("discNumber") or 1,
        disc_total=attrs.get("discCount"),
        compilation=attrs.get("isCompilation"),
    )


class _LocalizedTagResolver(TagResolver):
    async def get_tags(self, media, *, codec=None):
        tags = await super().get_tags(media, codec=codec)
        if not isinstance(media, Song):
            return tags
        attrs = (await media.get_metadata()).get("attributes", {})
        return replace(
            tags,
            title=attrs.get("name") or tags.title,
            artist=attrs.get("artistName") or tags.artist,
            album=attrs.get("albumName") or tags.album,
        )


async def _playlist_destination(media, formatter, names):
    playlist = await media.source.playlist.get_metadata()
    tags = PlaylistTags(playlist.title, playlist.artist, playlist.id, media.source.index + 1)
    path = formatter.get_playlist_path(tags)
    if names is not None:
        path = names.reserve(path, playlist.id)
    return tags, path


def download_urls(**kwargs) -> int:
    """Synchronous entry point for download_urls.

    Creates a new event loop appropriate for the platform.
    On Windows, ProactorEventLoop is used (supports subprocesses & async IO).
    """
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_download_urls_async(**kwargs))
    finally:
        loop.close()


# ══════════════════════════════════════════════════════════
# async entry point
# ══════════════════════════════════════════════════════════
async def _download_urls_async(
    *,
    urls: list[str],
    cookies_path: Path | None = None,
    use_wrapper: bool = False,
    wrapper_url: str = "http://127.0.0.1:8080",
    output_path: Path = Path("./Apple Music"),
    output_layout: OutputLayout = "artist_album",
    existing_library_path: Path | None = None,
    temp_path: Path = Path("./temp"),
    wvd_path: Path | None = None,
    nm3u8dlre_path: str = "N_m3u8DL-RE",
    ffmpeg_path: str = "ffmpeg",
    download_mode: DownloadMode = DownloadMode.NATIVE,
    codec_song: SongCodec = SongCodec.AAC_WEB,
    codec_music_video: MusicVideoCodec = MusicVideoCodec.H264,
    quality_post: UploadedVideoQuality = UploadedVideoQuality.BEST,
    synced_lyrics_format: SyncedLyricsFormat = SyncedLyricsFormat.LRC,
    cover_format: CoverFormat = CoverFormat.JPG,
    cover_size: int = 1200,
    truncate: int | None = None,
    audio_format: str | None = None,
    video_format: str | None = None,
    template_folder_album: str = "{album_artist}/{album}",
    template_folder_compilation: str = "Compilations/{album}",
    template_file_single_disc: str = "{track:02d} {title}",
    template_file_multi_disc: str = "{disc}-{track:02d} {title}",
    template_folder_no_album: str = "{artist}/Unknown Album",
    template_file_no_album: str = "{title}",
    template_file_playlist: str = "Playlists/{playlist_artist}/{playlist_title}",
    template_date: str = "%Y-%m-%dT%H:%M:%SZ",
    exclude_tags: str | None = None,
    overwrite: bool = False,
    save_cover: bool = False,
    save_playlist: bool = False,
    synced_lyrics_only: bool = False,
    no_synced_lyrics: bool = False,
    disable_music_video_skip: bool = False,
    read_urls_as_txt: bool = False,
    no_exceptions: bool = True,
    language: str = "en-US",
    log_callback: LogCallback | None = None,
    log_level: str = "INFO",
    progress_callback: Callable[[int, int], None] | None = None,
    parse_progress_callback: ParseProgressCallback | None = None,
) -> int:
    log = _get_logger("amdl.core", log_level, log_callback)
    codec_song = SongCodec(codec_song)
    library = None
    if existing_library_path and not synced_lyrics_only:
        try:
            root = existing_library_path.expanduser().resolve()
            if not root.is_dir():
                raise OSError(f"Not a directory: {root}")
            log.info("Scanning existing library: %s", root)
            library = await asyncio.to_thread(ExistingLibrary, root)
        except OSError as error:
            log.error("Could not scan existing library: %s", error)
            return 1

    inputs = []
    for url in urls:
        if read_urls_as_txt and not url.startswith(("http://", "https://", "isrc:")):
            path = Path(url).expanduser()
            if path.is_file():
                inputs.extend(path.read_text(encoding="utf-8-sig").splitlines())
                continue
        inputs.append(url)
    urls = list(dict.fromkeys(url.strip() for url in inputs if url.strip()))
    output_path = output_path.expanduser().resolve()
    folder, _, name = template_file_playlist.rpartition("/")
    formatter = OutputPathFormatter(
        output_path,
        album_folder_template=template_folder_album,
        compilation_folder_template=template_folder_compilation,
        no_album_folder_template=template_folder_no_album,
        playlist_folder_template=folder,
        playlist_file_template=name,
        single_disc_file_template=template_file_single_disc,
        multi_disc_file_template=template_file_multi_disc,
        no_album_file_template=template_file_no_album,
        truncate=truncate or None,
    )
    names = OutputNames.for_layout(formatter, output_layout)
    formatter.per_track_covers = names is not None
    lyrics_format = SyncedLyricsFormat(synced_lyrics_format)
    excluded = [name.strip().lower() for name in (exclude_tags or "").split(",") if name.strip()]
    if no_synced_lyrics and not synced_lyrics_only:
        excluded.append("lyrics")
    ffprobe = _resolve_ffprobe(ffmpeg_path)

    async with AsyncExitStack() as stack:
        wrapper = None
        try:
            if use_wrapper:
                client = await stack.enter_async_context(
                    httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(620, connect=5))
                )
                wrapper = await stack.enter_async_context(
                    await WrapperApi.create(base_url=wrapper_url, client=client)
                )
                api = await AppleMusicApi.from_wrapper(wrapper, language=language)
            else:
                if cookies_path is None:
                    raise ValueError("cookies_path is required in cookies mode")
                api = await AppleMusicApi.from_cookies(
                    str(cookies_path.expanduser().resolve()), language=language,
                )
            await stack.enter_async_context(api)
        except Exception as error:
            log.error("API init failed: %s", error)
            return 1

        if not api.active_subscription:
            log.error("No active subscription")
            return 1

        resolver = MediaResolver(api, auto_select=[
            *DEFAULT_AUTO_SELECT, SelectionKind.ARTIST_ALL_ALBUMS,
            SelectionKind.ARTIST_MUSIC_VIDEOS,
        ])
        downloader = _VerifiedDownloader(
            drm=None if synced_lyrics_only else Drm.from_widevine(
                api, device_path=str(wvd_path.expanduser().resolve()) if wvd_path else None,
            ),
            wrapper_api=wrapper,
            tag_resolver=_LocalizedTagResolver(wrapper_api=wrapper),
            path_formatter=formatter,
            temp_path=temp_path.expanduser().resolve(),
            ffprobe=ffprobe,
            log=log,
        )
        tracks, errors = await _discover_tracks(resolver, urls, log=log, progress=parse_progress_callback)
        if synced_lyrics_only:
            tracks = [item for item in tracks if isinstance(item[0], Song)]
        await _notify(progress_callback, 0, len(tracks))

        completed = 0
        done_files = []
        for media, metadata, title in tracks:
            is_song = isinstance(media, Song)
            try:
                playlist_tags, playlist_path = (None, None)
                if save_playlist and not synced_lyrics_only and media.source and media.source.playlist:
                    playlist_tags, playlist_path = await _playlist_destination(media, formatter, names)

                tags = _catalog_tags(media, metadata)
                if not synced_lyrics_only:
                    # Keep playback metadata (e.g. compilation and album artist)
                    # while honoring the requested localization for filenames.
                    try:
                        tags = await downloader.tag_resolver.get_tags(media)
                    except Exception as error:
                        log.debug("Playback tags unavailable for %s: %s", media.id, error)
                existing = library.find(media, metadata, tags) if library else None
                if existing:
                    if playlist_path:
                        await asyncio.to_thread(
                            write_existing_playlist_entry, playlist_path, playlist_tags, existing,
                        )
                    log.info('Skipped "%s": already in existing library (%s)', title, existing)
                else:
                    extension = ".m4a" if is_song else ".m4v"
                    if is_song and not synced_lyrics_only and await media.is_uploaded():
                        _, extension = await media.get_uploaded_stream()
                    path = formatter.get_media_path(media, tags, extension=extension, playlist=playlist_tags)
                    if names is not None:
                        path = names.reserve(path, f"{media.type}:{media.id}")
                    elif not is_song:
                        path = await asyncio.to_thread(formatter.resolve_video_path, path, media)

                    if synced_lyrics_only:
                        lyrics = await media.get_lyrics(
                            language=language,
                            syllable=lyrics_format.value.startswith("enhanced-"),
                        )
                        if not lyrics or not lyrics.is_synced:
                            raise RuntimeError("No synced lyrics available")
                        await asyncio.to_thread(
                            publish_bytes, lyrics.render(lyrics_format).encode("utf-8"),
                            path.with_suffix(lyrics_format.extension),
                            overwrite="replace" if overwrite else "skip",
                        )
                    else:
                        replace_file = overwrite
                        if not overwrite and path.is_file():
                            try:
                                await asyncio.to_thread(
                                    _validate_media_duration, path, _expected_duration_seconds(metadata),
                                    ffprobe, log, remove_invalid=False,
                                )
                            except _IncompleteMediaError:
                                replace_file = True
                                log.warning('Replacing incomplete "%s" after a successful download', title)

                        options = {}
                        if is_song:
                            fallbacks = [SongCodec.AAC] if codec_song == SongCodec.ALAC else []
                            options["codec_priority"] = list(dict.fromkeys([
                                codec_song, *fallbacks, SongCodec.AAC_WEB, SongCodec.AAC_HE_WEB,
                            ]))
                        elif isinstance(media, MusicVideo):
                            options["codec_priority"] = list(dict.fromkeys([
                                MusicVideoCodec(codec_music_video), MusicVideoCodec.H265, MusicVideoCodec.H264,
                            ]))
                        elif quality_post not in {UploadedVideoQuality.BEST, UploadedVideoQuality.ASK}:
                            options["quality"] = quality_post.value
                        log.info('Downloading "%s"', title)
                        for attempt in range(3):
                            try:
                                result = await downloader.download(
                                    media, path, overwrite=replace_file,
                                    exclude_tags=excluded, save_cover=save_cover,
                                    cover_format=cover_format, embedded_cover_size=cover_size,
                                    file_cover_size=cover_size,
                                    save_lyrics=is_song and not no_synced_lyrics,
                                    lyrics_file_format=lyrics_format, date_tag_template=template_date,
                                    **options,
                                )
                                break
                            except Exception:
                                if attempt == 2:
                                    raise
                                log.warning('Retrying "%s" (attempt %d/3)', title, attempt + 2)
                                await asyncio.sleep(1.5)
                        if playlist_path:
                            await asyncio.to_thread(
                                write_existing_playlist_entry, playlist_path, playlist_tags, result.path,
                            )
                        if result.status != MediaStatus.SKIPPED:
                            done_files.append(result.path)
                        if codec_song == SongCodec.ALAC and isinstance(result.codec, SongCodec):
                            if not result.codec.value.startswith("alac"):
                                log.warning('ALAC unavailable for "%s"; fell back to %s', title, result.codec.value)
            except Exception as error:
                errors += 1
                log.error('Failed "%s": %s', title, error, exc_info=not no_exceptions)
                continue
            completed += 1
            await _notify(progress_callback, completed, len(tracks))

        effective_audio_format = None if codec_song.value.startswith("alac") else audio_format
        if done_files and (effective_audio_format or video_format):
            from amdl.converter import convert_file_list, resolve_ffmpeg_executable

            try:
                executable = resolve_ffmpeg_executable(ffmpeg_path)
                if executable:
                    await asyncio.to_thread(
                        convert_file_list, done_files, effective_audio_format, video_format,
                        executable, log_callback or (lambda message: None),
                    )
            except Exception as error:
                log.error("Conversion failed: %s", error, exc_info=not no_exceptions)
                errors += 1

    log.info("Done (%d error(s))", errors)
    return errors
