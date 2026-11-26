from __future__ import annotations

import json
import logging
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from gamdl.api import AppleMusicApi
from gamdl.download import Downloader, MediaStatus
from gamdl.download.downloader import _PreparedFile
from gamdl.media import MediaResolver, Song, SongCodec

from amdl import core_downloader


class DurationValidationTests(unittest.TestCase):
    def test_catalog_duration_is_read_from_duration_in_millis(self) -> None:
        metadata = {"attributes": {"durationInMillis": 125_812}}

        self.assertAlmostEqual(
            core_downloader._expected_duration_seconds(metadata),
            125.812,
        )

    def test_truncated_file_is_rejected_and_removed(self) -> None:
        log = logging.getLogger("test.duration")
        with (
            patch.object(core_downloader, "_probe_media_duration", return_value=65.953),
            patch("pathlib.Path.unlink") as unlink,
        ):
            with self.assertRaisesRegex(RuntimeError, "incomplete media detected"):
                core_downloader._validate_media_duration(
                    "Campfire Song.m4a",
                    125.812,
                    "ffprobe",
                    log,
                )

        unlink.assert_called_once_with(missing_ok=True)

    def test_duration_within_tolerance_is_accepted(self) -> None:
        log = logging.getLogger("test.duration")
        with patch.object(core_downloader, "_probe_media_duration", return_value=69.1):
            core_downloader._validate_media_duration(
                "track.m4a",
                69.063,
                "ffprobe",
                log,
            )

    def test_probe_parses_ffprobe_output(self) -> None:
        completed = type(
            "Completed",
            (),
            {
                "returncode": 0,
                "stdout": json.dumps(
                    {
                        "streams": [{"duration": "125.812000"}],
                        "format": {"duration": "125.812000"},
                    }
                ),
                "stderr": "",
            },
        )()
        with patch.object(core_downloader.subprocess, "run", return_value=completed):
            duration = core_downloader._probe_media_duration("track.m4a", "ffprobe")

        self.assertAlmostEqual(duration, 125.812)

    def test_unverifiable_duration_is_an_error(self) -> None:
        log = logging.getLogger("test.duration")
        with patch.object(core_downloader, "_probe_media_duration", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "could not verify duration"):
                core_downloader._validate_media_duration(
                    "track.m4a",
                    125.812,
                    "ffprobe",
                    log,
                )


class StagedDownloadIntegrityTests(unittest.IsolatedAsyncioTestCase):
    async def test_fragment_failure_discards_partially_written_stream(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            destination = root / "output" / "track.m4a"
            scratch = root / "scratch"
            media = Song.from_metadata({"id": "123", "type": "songs"}, api=None)
            downloader = core_downloader._VerifiedDownloader(
                ffprobe="ffprobe", log=logging.getLogger("test.duration"), temp_path=scratch,
            )
            partial_paths = []

            async def save_partial(path, **_options):
                path.write_bytes(b"first fragment")
                partial_paths.append(path)
                raise OSError("could not download second fragment")

            stream = SimpleNamespace(codec=SongCodec.AAC_WEB)
            with (
                patch.object(Song, "get_stream", return_value=stream),
                patch("gamdl.download.downloader.Streamer") as streamer,
                patch.object(downloader.muxer, "remux_file") as remux,
            ):
                save = streamer.return_value.__aenter__.return_value.save
                save.side_effect = save_partial
                with self.assertRaisesRegex(OSError, "second fragment"):
                    await downloader.download(media, destination)

            save.assert_awaited_once()
            remux.assert_not_called()
            self.assertFalse(destination.exists())
            self.assertFalse(partial_paths[0].exists())
            self.assertEqual(list(scratch.iterdir()), [])

    async def test_duration_check_precedes_publication(self):
        for actual_duration, valid in ((65.953, False), (125.812, True)):
            with self.subTest(actual_duration=actual_duration), TemporaryDirectory() as directory:
                root = Path(directory).resolve()
                output = root / "output"
                output.mkdir()
                destination = output / "track.m4a"
                destination.write_bytes(b"previous download")
                scratch = root / "scratch"
                media = Song.from_metadata({
                    "id": "123", "type": "songs",
                    "attributes": {"durationInMillis": 125_812},
                }, api=None)
                downloader = core_downloader._VerifiedDownloader(
                    ffprobe="ffprobe", log=logging.getLogger("test.duration"), temp_path=scratch,
                )
                staged_paths = []

                async def stage_file(_downloader, _media, directory, **_options):
                    staged = directory / "media.m4a"
                    staged.write_bytes(b"new download")
                    staged_paths.append(staged)
                    return _PreparedFile(staged, SongCodec.AAC_WEB, ("none",))

                with (
                    patch.object(Downloader, "_prepare_file", stage_file),
                    patch.object(core_downloader, "_probe_media_duration", return_value=actual_duration) as probe,
                ):
                    if not valid:
                        with self.assertRaisesRegex(RuntimeError, "incomplete media detected"):
                            await downloader.download(media, destination, overwrite=True)
                        self.assertEqual(destination.read_bytes(), b"previous download")
                    else:
                        result = await downloader.download(media, destination, overwrite=True)
                        self.assertEqual(result.status, MediaStatus.OVERWRITTEN)
                        self.assertEqual(destination.read_bytes(), b"new download")

                probe.assert_called_once_with(staged_paths[0], "ffprobe")
                self.assertFalse(staged_paths[0].exists())
                self.assertEqual(list(scratch.iterdir()), [])


class PlaylistPaginationTests(unittest.IsolatedAsyncioTestCase):
    playlist_id = "pl.1234567890abcdef1234567890abcdef"
    url = f"https://music.apple.com/us/playlist/test/{playlist_id}"
    endpoint = f"/v1/catalog/us/playlists/{playlist_id}"
    tracks_path = f"{endpoint}/tracks"
    next_path = f"{tracks_path}?offset=1&limit=2"

    async def discover(self, pages, *, track_count):
        api = AppleMusicApi(None, None, "us", "en-US")
        playlist = {
            "id": self.playlist_id,
            "type": "playlists",
            "attributes": {"trackCount": track_count},
            "relationships": {"tracks": pages[self.tracks_path]},
        }
        responses = {self.endpoint: {"data": [playlist]}, **pages}

        async def request(path, **_options):
            return responses[path]

        log = logging.getLogger("test.playlist")
        with (
            patch.object(api, "_get", new=AsyncMock(side_effect=request)) as get_page,
            self.assertLogs(log, level="INFO") as logs,
        ):
            tracks, errors = await core_downloader._discover_tracks(
                MediaResolver(api), [self.url], log=log, progress=None,
            )
        return tracks, errors, [call.args[0] for call in get_page.await_args_list], logs.output

    async def test_all_next_pages_are_loaded(self):
        tracks, errors, requested, _ = await self.discover({
            self.tracks_path: {"data": [{"id": "1", "type": "songs"}], "next": self.next_path},
            self.next_path: {"data": [{"id": "2", "type": "songs"}, {"id": "3", "type": "songs"}]},
        }, track_count=3)

        self.assertEqual(errors, 0)
        self.assertEqual([media.id for media, _, _ in tracks], ["1", "2", "3"])
        self.assertEqual([path for path in requested if path != self.endpoint],
                         [self.tracks_path, self.next_path])

    async def test_short_playlist_fails_instead_of_marking_success(self):
        _, errors, _, logs = await self.discover({
            self.tracks_path: {"data": [{"id": "1", "type": "songs"}]},
        }, track_count=150)

        self.assertEqual(errors, 1, logs)
        self.assertTrue(any("loaded 1 of 150" in line.lower() for line in logs), logs)

    async def test_repeated_cursor_fails_instead_of_looping_forever(self):
        _, errors, requested, logs = await self.discover({
            self.tracks_path: {"data": [{"id": "1", "type": "songs"}], "next": self.next_path},
            self.next_path: {"data": [], "next": self.next_path},
        }, track_count=3)

        self.assertEqual(errors, 1, logs)
        self.assertEqual(requested.count(self.next_path), 1)
        self.assertTrue(any("pagination cursor" in line.lower() for line in logs), logs)


if __name__ == "__main__":
    unittest.main()
