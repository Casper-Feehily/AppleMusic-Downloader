import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from gamdl.api import AppleMusicApi
from gamdl.download import Downloader
from gamdl.download.downloader import _PreparedFile
from gamdl.download.tag_resolver import TagResolver
from gamdl.media import SongCodec
from mutagen.id3 import TALB, TIT2, TPE1
from mutagen.wave import WAVE

from amdl import core_downloader
from amdl.server import DownloadRequest
from amdl.task_manager import DownloadTask, TaskManager


class IncrementalDownloadTests(IsolatedAsyncioTestCase):
    async def test_task_skips_a_renamed_song_in_a_subfolder_and_keeps_playlist_entry(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            library = root / "previous"
            existing = library / "Moved" / "Renamed.wav"
            existing.parent.mkdir(parents=True)
            with wave.open(str(existing), "wb") as audio:
                audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                audio.writeframes(b"\0" * 1600)
            audio = WAVE(existing)
            audio.add_tags()
            audio.tags.add(TIT2(encoding=3, text=["Café"]))
            audio.tags.add(TPE1(encoding=3, text=["Artist"]))
            audio.tags.add(TALB(encoding=3, text=["Original Album"]))
            audio.save()
            original = existing.read_bytes()
            (library / "Damaged.m4a").write_bytes(b"invalid audio")

            output = root / "new"
            playlist = output / "Playlists" / "Mix.m3u8"
            playlist.parent.mkdir(parents=True)
            playlist.write_text("\n\n../previously-saved.m4a\n", encoding="utf-8")
            playlist_url = "https://music.apple.com/us/playlist/test/pl.1234567890abcdef1234567890abcdef"

            async def iter_playlist_tracks(_playlist_id, *, is_library):
                self.assertFalse(is_library)
                for index, album in enumerate(("Other Album", "Original Album"), start=1):
                    yield {
                        "id": str(index),
                        "type": "songs",
                        "attributes": {"name": "Cafe\u0301", "artistName": "Artist", "albumName": album},
                    }

            staged_ids = []

            async def stage_file(_downloader, media, directory, **_options):
                staged_ids.append(media.id)
                staged = directory / "media.m4a"
                staged.write_bytes(b"new download")
                return _PreparedFile(staged, SongCodec.AAC_WEB, ("none",))

            api = AsyncMock(spec=AppleMusicApi)
            api.__aenter__.return_value = api
            api.active_subscription = True
            api.iter_playlist_tracks = iter_playlist_tracks
            api.get_playlist.return_value = {"data": [{"attributes": {"name": "Mix"}}]}

            cookies = root / "cookies.txt"
            cookies.touch()
            request = DownloadRequest(
                urls=[playlist_url], cookies_path=str(cookies),
                output_path=str(output), existing_library_path=str(library),
                save_playlist=True, overwrite=True, no_synced_lyrics=True,
                template_file_single_disc="{title_id}", template_file_playlist="Playlists/{playlist_title}",
                template_folder_album="{album}", temp_path=str(root / "temp"),
            )
            manager = TaskManager()
            task = DownloadTask("incremental", request.model_dump())
            manager._tasks[task.id] = task
            with (
                patch.object(AppleMusicApi, "from_cookies", return_value=api),
                patch.object(TagResolver, "get_tags", side_effect=RuntimeError("No playback metadata")),
                patch.object(Downloader, "_prepare_file", stage_file),
            ):
                await manager._execute_download(task.id)

            self.assertEqual(staged_ids, ["1"], task.logs)
            new_audio = output / "Other Album" / "1.m4a"
            self.assertEqual(new_audio.read_bytes(), b"new download")
            self.assertFalse((output / "Original Album" / "2.m4a").exists())
            self.assertEqual(existing.read_bytes(), original)
            self.assertEqual(task.progress, (2, 2))
            self.assertEqual(task.error_count, 0)
            lines = playlist.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "#EXTM3U")
            entries = [line for line in lines if not line.startswith("#")]
            self.assertEqual([(playlist.parent / entry).resolve() for entry in entries],
                             [new_audio.resolve(), existing.resolve(), output / "previously-saved.m4a"])

    async def test_missing_library_fails_before_initializing_apple_music(self):
        with TemporaryDirectory() as directory:
            logs = []
            with patch.object(AppleMusicApi, "from_cookies") as from_cookies:
                errors = await core_downloader._download_urls_async(
                    urls=["playlist"], cookies_path=Path(directory) / "cookies.txt",
                    existing_library_path=Path(directory) / "missing", log_callback=logs.append,
                )
            from_cookies.assert_not_awaited()
            self.assertEqual(errors, 1)
            self.assertTrue(any("existing library" in line.lower() for line in logs))
