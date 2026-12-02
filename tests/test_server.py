from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from amdl import cli, server
from amdl.task_manager import DownloadTask, TaskManager, TaskStatus


class PortAndCliTests(unittest.TestCase):
    def test_explicit_and_environment_ports_are_honored(self):
        with patch.dict(os.environ, {"PORT": "9088"}), patch("uvicorn.run") as run:
            server.run_server(host="127.0.0.1", port=9050)
            self.assertEqual(run.call_args.kwargs["port"], 9050)
            server.run_server()
            self.assertEqual(run.call_args.kwargs["port"], 9088)

    def test_legacy_server_flag_accepts_short_options(self):
        with (
            patch("sys.argv", ["amdl", "-p", "8888", "--server", "-l", "debug"]),
            patch.object(server, "run_server") as run,
        ):
            cli.main()
        run.assert_called_once_with(host="127.0.0.1", port=8888, log_level="debug")


class ApiCompatibilityTests(unittest.TestCase):
    def test_download_accepts_existing_cookie_path_and_upstream_field_alias(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            cookies = Path(temp_dir, "upstream-api-test-cookies.txt")
            cookies.touch()
            with patch.object(server, "DATA_DIR", cookies.parent):
                request = server.DownloadRequest(
                    urls=["https://music.apple.com/us/song/test/123"],
                    cookies_path=cookies.name,
                    quality_uploaded_video="BEST",
                    audio_format=" ",
                    truncate=0,
                    template_file_single_disc=" ",
                )
        self.assertEqual(request.cookies_path, str(cookies.resolve()))
        self.assertEqual(request.model_dump()["quality_post"], "best")
        self.assertIsNone(request.audio_format)
        self.assertIsNone(request.truncate)
        self.assertEqual(request.template_file_single_disc, "{track:02d} {title}")

    def test_task_history_and_json_ping(self):
        manager = TaskManager()
        active = DownloadTask("active", {})
        done = DownloadTask("done", {})
        done.status = TaskStatus.COMPLETED
        manager._tasks.update({active.id: active, done.id: done})
        with (
            patch.object(server, "get_task_manager", return_value=manager),
            patch.object(server, "ensure_dependencies_async"),
            TestClient(server.app) as client,
        ):
            with client.websocket_connect("/api/ws/active") as socket:
                self.assertEqual(socket.receive_json()["type"], "subscribed")
                socket.send_text(json.dumps({"type": "ping"}))
                self.assertEqual(socket.receive_json(), {"type": "pong"})
            self.assertEqual(client.delete("/api/tasks").json()["cleared_count"], 1)
            self.assertEqual(client.get("/api/tasks/done").status_code, 404)
            self.assertEqual(client.get("/api/tasks/active").status_code, 200)
            self.assertEqual(client.delete("/api/tasks/active?delete=true").status_code, 200)
            self.assertEqual(client.get("/api/tasks/active").status_code, 404)
