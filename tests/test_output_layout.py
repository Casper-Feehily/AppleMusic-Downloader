from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from gamdl.api import AppleMusicApi
from gamdl.download import Downloader
from gamdl.download.downloader import _PreparedFile
from gamdl.download.tag_resolver import TagResolver
from gamdl.media import Cover, Song, SongCodec
from gamdl.media.song.lyrics import Lyrics, LyricsLine

from amdl.server import DownloadRequest
from amdl.task_manager import DownloadTask, TaskManager

PLAYLIST_URL = "https://music.apple.com/us/playlist/test/pl.1234567890abcdef1234567890abcdef"


class DownloadOutputLayoutTests(IsolatedAsyncioTestCase):
    async def test_download_paths_follow_the_task_layout(self):
        cases = {
            None: [
                "Custom/First Album/01 Same Song",
                "Compilations/Second Album/01 Same Song",
                "Singer/Unknown Album/Same Song",
            ],
            "artist": ["Singer/Same Song", "Singer/Same Song（1）", "Singer/Same Song（2）"],
            "flat": ["Same Song（2）", "Same Song（3）", "Same Song（4）"],
        }
        songs = {
            str(index): {
                "id": str(index),
                "type": "songs",
                "attributes": {
                    "name": "Same Song",
                    "albumName": album,
                    "artistName": "Singer",
                    "albumArtistName": "Album Artist",
                    "trackNumber": 1,
                    "isCompilation": index == 2,
                    "artwork": {"url": f"https://art.example/{index}"},
                },
            }
            for index, album in enumerate(("First Album", "Second Album", None), start=1)
        }

        async def iter_playlist_tracks(_playlist_id, *, is_library):
            self.assertFalse(is_library)
            yield songs["1"]

        async def get_song(song_id, **_options):
            return {"data": [songs[song_id]]}

        async def stage_file(_downloader, media, directory, **_options):
            staged = directory / "media.m4a"
            staged.write_text(media.id, encoding="utf-8")
            return _PreparedFile(staged, SongCodec.AAC_WEB, ("none",))

        async def get_cover_bytes(cover, **_options):
            return b"\xff\xd8\xff" + cover.url.rsplit("/", 1)[-1].encode()

        async def get_lyrics(media, **_options):
            return Lyrics(stanzas=[[LyricsLine(media.id, start=0, end=1000)]])

        for layout, expected in cases.items():
            with self.subTest(layout=layout), TemporaryDirectory() as directory:
                root = Path(directory)
                output = root / "music"
                if layout == "flat":
                    output.mkdir()
                    (output / "same song.mp3").write_bytes(b"existing audio")
                    (output / "Same Song（1）.lrc").write_text("existing lyrics", encoding="utf-8")
                cookies = root / "cookies.txt"
                cookies.touch()
                layout_fields = {"output_layout": layout} if layout is not None else {}
                request = DownloadRequest(
                    urls=[
                        PLAYLIST_URL,
                        "https://music.apple.com/us/song/2",
                        "https://music.apple.com/us/song/3",
                    ],
                    cookies_path=str(cookies),
                    output_path=str(output), temp_path=str(root / "temp"),
                    template_folder_album="Custom/{album}",
                    save_cover=True, save_playlist=True, overwrite=layout == "flat",
                    **layout_fields,
                )
                api = AsyncMock(spec=AppleMusicApi)
                api.__aenter__.return_value = api
                api.active_subscription = True
                api.iter_playlist_tracks = iter_playlist_tracks
                api.get_song.side_effect = get_song
                api.get_playlist.return_value = {
                    "data": [{"attributes": {"name": "Mix", "curatorName": "Curator"}}],
                }
                manager = TaskManager()
                task = DownloadTask("layout", request.model_dump())
                manager._tasks[task.id] = task
                with (
                    patch.object(AppleMusicApi, "from_cookies", return_value=api),
                    patch.object(TagResolver, "get_tags", side_effect=RuntimeError("No playback metadata")),
                    patch.object(Downloader, "_prepare_file", stage_file),
                    patch.object(Cover, "get_cover_bytes", get_cover_bytes),
                    patch.object(Song, "get_lyrics", get_lyrics),
                ):
                    await manager._execute_download(task.id)

                self.assertEqual(task.error_count, 0, task.logs)
                self.assertEqual(task.progress, (3, 3))
                self.assertEqual(
                    sorted(path.relative_to(output).as_posix() for path in output.rglob("*.m4a")),
                    sorted(f"{stem}.m4a" for stem in expected),
                )
                for index, stem in enumerate(expected, start=1):
                    self.assertEqual((output / f"{stem}.m4a").read_text(encoding="utf-8"), str(index))
                    self.assertEqual(
                        (output / f"{stem}.lrc").read_text(encoding="utf-8").strip(),
                        f"[00:00.00]{index}",
                    )
                playlist = (
                    output / "Playlists/Curator/Mix.m3u8" if layout is None
                    else output / "Mix.m3u8"
                )
                lines = playlist.read_text(encoding="utf-8").splitlines()
                self.assertEqual(lines[0], "#EXTM3U")
                entries = [line for line in lines if not line.startswith("#")]
                self.assertEqual(
                    [(playlist.parent / entry).resolve() for entry in entries],
                    [(output / f"{expected[0]}.m4a").resolve()],
                )
                if layout == "flat":
                    self.assertEqual((output / "same song.mp3").read_bytes(), b"existing audio")
                    self.assertEqual((output / "Same Song（1）.lrc").read_text(encoding="utf-8"), "existing lyrics")
                for index, stem in enumerate(expected, start=1):
                    cover = (
                        (output / stem).parent / "Cover.jpg" if layout is None
                        else output / f"{stem}.jpg"
                    )
                    self.assertEqual(cover.read_bytes(), b"\xff\xd8\xff" + str(index).encode())
