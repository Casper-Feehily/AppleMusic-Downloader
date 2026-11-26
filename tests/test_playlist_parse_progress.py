from __future__ import annotations

import logging
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from gamdl.api import AppleMusicApi
from gamdl.media import MediaResolver, Song

from amdl import core_downloader, server, task_manager
from amdl.task_manager import DownloadTask, TaskManager, TaskStatus

PLAYLIST_URL = "https://music.apple.com/us/playlist/test/pl.1234567890abcdef1234567890abcdef"


class PlaylistParseTests(unittest.IsolatedAsyncioTestCase):
    async def test_counts_paginated_entries_including_repeats_and_unavailable_tracks(self):
        repeated = {"id": "123", "type": "songs", "attributes": {"name": "Repeat"}}
        unavailable = {"id": "456", "type": "songs", "attributes": {"name": "Unavailable"}}
        endpoint = "/v1/catalog/us/playlists/" + PLAYLIST_URL.rsplit("/", 1)[-1]
        first_path = f"{endpoint}/tracks"
        next_path = f"{first_path}?offset=1"
        updates = []
        api = AppleMusicApi(None, None, "us", "en-US")

        async def request_page(path, **_options):
            if path == endpoint:
                return {"data": [{"attributes": {"trackCount": 3}}]}
            if path == first_path:
                return {"data": [repeated], "next": next_path}
            self.assertEqual(path, next_path)
            self.assertEqual(updates[-1]["completed"], 1)
            self.assertEqual(updates[-1]["current_title"], "Repeat")
            return {"data": [repeated, unavailable]}

        get_metadata = Song.get_metadata

        async def resolve_metadata(media):
            if media.id == unavailable["id"]:
                raise ValueError("Unavailable")
            return await get_metadata(media)

        with (
            patch.object(api, "_get", new=AsyncMock(side_effect=request_page)) as get_page,
            patch.object(Song, "get_metadata", resolve_metadata),
        ):
            tracks, errors = await core_downloader._discover_tracks(
                MediaResolver(api), [PLAYLIST_URL],
                log=logging.getLogger("test.playlist"), progress=updates.append,
            )

        self.assertIn(next_path, [call.args[0] for call in get_page.await_args_list])
        self.assertEqual(errors, 1)
        self.assertEqual([(media.id, media.source.index) for media, _, _ in tracks],
                         [("123", 0), ("123", 1)])
        self.assertEqual(updates[0], {"completed": 0, "total": None, "current_title": ""})
        self.assertTrue(any(p and p["completed"] == 2 and p["current_title"] == "Repeat"
                            for p in updates))
        self.assertEqual(updates[-2]["completed"], 3)
        self.assertEqual(updates[-2]["total"], 3)
        self.assertIsNone(updates[-1])

    async def test_task_exposes_parsing_in_rest_and_websocket_without_changing_download_count(self):
        manager = TaskManager()
        task = DownloadTask("playlist", {"urls": [PLAYLIST_URL], "cookies_path": "cookies.txt"})
        task.status = TaskStatus.RUNNING
        manager._tasks[task.id] = task
        messages = []

        async def send_json(message):
            messages.append(message)

        async def download(**kwargs):
            progress = {"completed": 1, "total": 3, "current_title": "Repeat"}
            report = kwargs.get("parse_progress_callback")
            self.assertIsNotNone(report, "Tasks must receive metadata progress from the downloader")
            await report(progress)
            snapshot = await server.get_task(task.id)
            self.assertEqual(snapshot.model_dump()["parsing"], progress)
            self.assertEqual(snapshot.progress["completed"], 0)
            await manager.subscribe(task.id, SimpleNamespace(send_json=send_json))
            self.assertEqual(messages[-1]["parsing"], progress)
            await report(None)
            await kwargs["progress_callback"](1, 3)
            return 2

        await manager.subscribe(task.id, SimpleNamespace(send_json=send_json))
        with (
            patch.object(task_manager, "_download_urls_async", download),
            patch.object(server, "get_task_manager", return_value=manager),
        ):
            await manager._execute_download(task.id)
            snapshot = await server.get_task(task.id)

        self.assertEqual(snapshot.status, "completed")
        self.assertEqual(snapshot.progress["completed"], 1)
        self.assertIsNone(snapshot.model_dump()["parsing"])
        self.assertTrue(any(
            m["type"] == "parsing" and m["parsing"] is not None for m in messages
        ))
        self.assertTrue(any(
            m["type"] == "parsing" and m["parsing"] is None for m in messages
        ))
