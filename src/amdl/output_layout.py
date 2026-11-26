"""Allocate filenames for downloads that share an output folder."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Literal
from unicodedata import normalize

from gamdl.download import Downloader, FileResult, FileStatus, OverwritePolicy, PathFormatter
from gamdl.download.publication import publish_bytes_result
from gamdl.media import Song

OutputLayout = Literal["artist_album", "artist", "flat"]


def _name_key(name: str) -> str:
    return normalize("NFC", name).casefold()


class OutputNames:
    def __init__(self) -> None:
        self._used_by_folder: dict[Path, set[str]] = {}
        self._assigned: dict[tuple[Path, str], Path] = {}

    @classmethod
    def for_layout(cls, base: PathFormatter, layout: OutputLayout) -> OutputNames | None:
        if layout == "artist_album":
            return None
        folder = "{artist}" if layout == "artist" else ""
        base.album_folder_template = folder
        base.compilation_folder_template = folder
        base.no_album_folder_template = folder
        base.single_disc_file_template = "{title}"
        base.multi_disc_file_template = "{title}"
        base.no_album_file_template = "{title}"
        base.playlist_folder_template = ""
        base.playlist_file_template = "{playlist_title}"
        return cls()

    def reserve(self, path: Path, identity: str) -> Path:
        """Reserve one stem for the media file and its companion files."""
        key = (path, identity)
        assigned = self._assigned.get(key)
        if assigned is not None:
            return assigned

        used = self._used_by_folder.get(path.parent)
        if used is None:
            try:
                used = {_name_key(entry.stem) for entry in path.parent.iterdir()}
            except FileNotFoundError:
                used = set()
            self._used_by_folder[path.parent] = used

        stem = path.stem
        index = 0
        while _name_key(stem) in used:
            index += 1
            stem = f"{path.stem}（{index}）"
        used.add(_name_key(stem))
        assigned = path.with_name(stem + path.suffix)
        self._assigned[key] = assigned
        return assigned



class OutputPathFormatter(PathFormatter):
    """Support AMDL's root-level paths with Gamdl's filename sanitization."""

    names: OutputNames | None = None
    per_track_covers = False

    def _path(self, folder_template, file_template, fields, extension):
        if folder_template:
            return super()._path(folder_template, file_template, fields, extension)
        path = super()._path("_", file_template, fields, extension)
        return self.output_dir / path.relative_to(self.output_dir / "_")

    def get_media_path(self, media, tags, **options):
        path = super().get_media_path(media, tags, **options)
        if self.names is None:
            return path
        return self.names.reserve(path, f"{media.type}:{media.id}")

    def get_playlist_path(self, playlist):
        path = super().get_playlist_path(playlist)
        if self.names is None:
            return path
        return self.names.reserve(path, playlist.playlist_id or playlist.title or "")



class LayoutDownloader(Downloader):
    """Write per-track artwork for layouts that mix different albums."""

    async def _save_sidecars(self, media, destination, **options):
        if (
            not isinstance(self.path_formatter, OutputPathFormatter)
            or not self.path_formatter.per_track_covers
            or not isinstance(media, Song)
            or not options["save_cover"]
        ):
            return await super()._save_sidecars(media, destination, **options)

        extension = "." + options["cover_format"].value
        cover_path = destination.with_suffix(extension)
        policy = options["overwrite"]
        if policy == OverwritePolicy.SKIP and cover_path.is_file():
            cover_result = FileResult(cover_path, FileStatus.SKIPPED)
        else:
            data = options["prepared_cover"] if options["embedded_cover_size"] == options["file_cover_size"] else None
            if data is None and (cover := await media.get_cover()) is not None:
                size = options["file_cover_size"]
                data = await cover.get_cover_bytes(width=size, height=size, format=options["cover_format"].value)
            if not data:
                cover_result = FileResult(None, FileStatus.UNAVAILABLE)
            else:
                if data.startswith(b"\xff\xd8\xff"):
                    cover_path = destination.with_suffix(".jpg")
                elif data.startswith(b"\x89PNG\r\n\x1a\n"):
                    cover_path = destination.with_suffix(".png")
                else:
                    raise ValueError("Cover sidecar must contain JPEG or PNG bytes")
                status = await asyncio.to_thread(publish_bytes_result, data, cover_path, overwrite=policy)
                cover_result = FileResult(cover_path, status)

        if on_result := options.get("on_result"):
            on_result("cover", cover_result)
        options["save_cover"] = False
        _, lyrics = await super()._save_sidecars(media, destination, **options)
        return cover_result, lyrics
