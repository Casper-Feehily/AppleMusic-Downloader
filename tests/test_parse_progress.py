from __future__ import annotations

import asyncio
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from gamdl.media import DEFAULT_AUTO_SELECT, MediaResolver, SelectionKind, Song

from amdl import core_downloader, task_manager
from amdl.server import TaskInfoResponse
from amdl.task_manager import DownloadTask, TaskManager, TaskStatus


class ParseProgressTests(unittest.IsolatedAsyncioTestCase):
    async def test_artist_discovery_reports_progress_across_subalbums(self):
        async def iter_artist_relationship(_artist_id, relationship):
            if relationship == "albums":
                for album in range(2):
                    yield {"id": str(album), "type": "albums"}

        async def iter_album_tracks(album_id, *, is_library):
            self.assertFalse(is_library)
            for index in range(2):
                yield {
                    "id": f"{album_id}{index}", "type": "songs",
                    "attributes": {"name": f"{album_id}/{index}"},
                }

        api = SimpleNamespace(
            iter_artist_relationship=iter_artist_relationship,
            iter_album_tracks=iter_album_tracks,
        )
        resolver = MediaResolver(
            api, auto_select=[*DEFAULT_AUTO_SELECT, SelectionKind.ARTIST_ALL_ALBUMS],
        )
        updates = []
        tracks, errors = await core_downloader._discover_tracks(
            resolver, ["https://music.apple.com/us/artist/42"],
            log=logging.getLogger("test.parse"), progress=updates.append,
        )

        self.assertEqual(errors, 0)
        self.assertEqual([(media.source.id, media.source.index) for media, _, _ in tracks],
                         [("0", 0), ("0", 1), ("1", 0), ("1", 1)])
        self.assertEqual([title for _, _, title in tracks], ["0/0", "0/1", "1/0", "1/1"])
        titles = [p["current_title"] for p in updates if p and p["completed"]]
        self.assertEqual(list(dict.fromkeys(titles)), ["0/0", "0/1", "1/0", "1/1"])
        self.assertEqual(updates[-2]["total"], 4)
        self.assertIsNone(updates[-1])

    async def test_discovery_reports_each_track_before_requesting_the_next(self):
        updates = []
        api = SimpleNamespace()

        async def from_url(_url):
            for index in range(100):
                if index:
                    self.assertEqual(updates[-1]["completed"], index)
                    self.assertEqual(updates[-1]["current_title"], f"Song {index - 1}")
                media_id = str(index)
                yield Song.from_metadata({
                    "id": media_id, "type": "songs",
                    "attributes": {"name": f"Song {index}"},
                }, api=api)

        async def report(update):
            updates.append(update)

        tracks, errors = await core_downloader._discover_tracks(
            SimpleNamespace(from_url=from_url), ["playlist"],
            log=logging.getLogger("test.parse"), progress=report,
        )
        self.assertEqual(errors, 0)
        self.assertEqual(len(tracks), 100)
        self.assertEqual(updates[0], {"completed": 0, "total": None, "current_title": ""})
        self.assertEqual(updates[-2], {"completed": 100, "total": 100, "current_title": "Song 99"})
        self.assertIsNone(updates[-1])

    async def test_unknown_total_and_new_url_reset(self):
        updates = []
        api = SimpleNamespace()

        async def from_url(url):
            yield Song.from_metadata({
                "id": url, "type": "songs", "attributes": {"name": url},
            }, api=api)

        tracks, errors = await core_downloader._discover_tracks(
            SimpleNamespace(from_url=from_url), ["one", "two"],
            log=logging.getLogger("test.parse"), progress=updates.append,
        )
        self.assertEqual(errors, 0)
        self.assertEqual([title for _, _, title in tracks], ["one", "two"])
        self.assertEqual(
            [(p["completed"], p["total"], p["current_title"]) if p is not None else None
             for p in updates],
            [(0, None, ""), (1, None, "one"), (1, 1, "one"), None,
             (0, None, ""), (1, None, "two"), (1, 1, "two"), None],
        )

    async def test_parse_failure_does_not_count_as_download_success(self):
        manager = TaskManager()
        task = DownloadTask("parse-error", {"urls": ["playlist"]})
        task.status = TaskStatus.RUNNING
        manager._tasks[task.id] = task
        snapshots = []

        async def download(**kwargs):
            await kwargs["parse_progress_callback"]({"completed": 3, "total": 10, "current_title": "Third song"})
            snapshots.append(TaskInfoResponse(**task.to_dict()))
            return 3

        with patch.object(task_manager, "_download_urls_async", download):
            await manager._execute_download(task.id)

        snapshot = snapshots[0]
        self.assertEqual(snapshot.phase, "parsing")
        self.assertEqual(snapshot.parsing, {"completed": 3, "total": 10, "current_title": "Third song"})
        self.assertEqual(snapshot.progress["completed"], 0)
        self.assertEqual(task.status, TaskStatus.FAILED)

    async def test_download_phase_and_websocket_subscription_include_parse_state(self):
        manager = TaskManager()
        task = DownloadTask("phases", {"urls": ["playlist"]})
        task.status = TaskStatus.RUNNING
        manager._tasks[task.id] = task
        socket = SimpleNamespace(send_json=AsyncMock())

        async def download(**kwargs):
            await kwargs["parse_progress_callback"]({"completed": 1, "total": 2, "current_title": "Second"})
            await manager.subscribe(task.id, socket)
            snapshot = socket.send_json.call_args.args[0]
            self.assertEqual(snapshot["phase"], "parsing")
            self.assertEqual(snapshot["parsing"]["completed"], 1)
            await kwargs["progress_callback"](0, 2)
            self.assertEqual(task.phase, "downloading")
            await kwargs["progress_callback"](2, 2)
            return 0

        with patch.object(task_manager, "_download_urls_async", download):
            await manager._execute_download(task.id)
        self.assertEqual(task.status, TaskStatus.COMPLETED)

    async def test_cancelled_parse_cannot_update_progress(self):
        manager = TaskManager()
        task = DownloadTask("cancelled", {"urls": ["playlist"]})
        manager._tasks[task.id] = task

        async def download(**kwargs):
            task.cancelled = True
            await kwargs["parse_progress_callback"]({"completed": 1, "total": 2, "current_title": "Song"})

        with patch.object(task_manager, "_download_urls_async", download):
            with self.assertRaises(asyncio.CancelledError):
                await manager._execute_download(task.id)


if __name__ == "__main__":
    unittest.main()
