from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from gamdl.api import AppleMusicApi
from gamdl.download import Downloader
from gamdl.download.downloader import _PreparedFile

from amdl import server, task_manager as task_manager_module
from amdl.core_downloader import _download_urls_async
from amdl.enums import SongCodec
from amdl.server import DownloadRequest, WrapperLoginRequest
from amdl.task_manager import DownloadTask, TaskManager


class WrapperRequestTests(unittest.IsolatedAsyncioTestCase):
    INFO = {
        "version": "1.0.0",
        "protocol_version": 1,
        "context_format": "temari",
        "profile": "apple-music-1109-arm64-v8a",
        "architecture": "arm64-v8a",
        "linux_architecture": "aarch64",
        "context_supported": True,
        "decryption": "client_side",
        "features": ["session", "two_factor", "credentials", "playback", "context"],
    }
    CHALLENGE = {"status": "challenge", "kind": "two_factor", "challenge_id": "private-id"}

    @staticmethod
    def error(code: str, status: int = 503) -> httpx.Response:
        return httpx.Response(status, json={"error": {
            "code": code, "retryable": True, "restart_required": False,
        }})

    async def test_local_wrapper_ignores_proxy_environment(self) -> None:
        responses = [
            httpx.Response(200, json=self.INFO),
            httpx.Response(200, json={
                "state": "authenticated", "storefront": "143441",
                "music_user_token": "private-token",
            }),
        ]
        with (
            patch.dict(os.environ, {"HTTP_PROXY": "unsupported://proxy.invalid:80", "NO_PROXY": "", "no_proxy": ""}),
            patch.object(httpx.AsyncHTTPTransport, "handle_async_request", AsyncMock(side_effect=responses)) as send,
        ):
            status = await server.wrapper_status("http://127.0.0.1")
        self.assertEqual(status, {
            "reachable": True, "version": "1.0.0", "compatible": True,
            "authenticated": True, "auth_state": "authenticated", "playback_ready": True,
        })
        self.assertEqual(
            [str(call.args[0].url) for call in send.await_args_list],
            ["http://127.0.0.1:8080/info", "http://127.0.0.1:8080/session"],
        )

    async def test_status_guides_users_when_info_is_not_a_wrapper_response(self) -> None:
        for response in (
            httpx.Response(200, text="<html>secret-body</html>"),
            httpx.Response(200, json={"status": "ok"}),
            httpx.Response(302, headers={"Location": "/secret-redirect"}),
            httpx.Response(404, text="secret-body"),
        ):
            with self.subTest(status=response.status_code, body=response.content):
                with (
                    patch.object(server, "_wrapper_request", AsyncMock(return_value=response)),
                    self.assertRaises(HTTPException) as raised,
                ):
                    await server.wrapper_status("http://127.0.0.1:8080")
                self.assertEqual(raised.exception.status_code, 502)
                self.assertIn("/info", raised.exception.detail)
                self.assertIn("/health", raised.exception.detail)
                self.assertNotIn("secret", raised.exception.detail)

    async def test_status_rejects_incompatible_profiles_before_accessing_session(self) -> None:
        for change in (
            {"version": "0.0.2"}, {"protocol_version": True},
            {"profile": "apple-music-1109-x86_64"}, {"architecture": "unknown"},
            {"context_supported": False}, {"context_format": "unknown"}, {"decryption": "server_side"},
        ):
            with self.subTest(change=change):
                with patch.object(server, "_wrapper_request", AsyncMock(
                    return_value=httpx.Response(200, json={**self.INFO, **change}),
                )) as send:
                    status = await server.wrapper_status("http://localhost:9001")
                self.assertTrue(status["reachable"])
                self.assertFalse(status["compatible"])
                self.assertFalse(status["playback_ready"])
                send.assert_awaited_once_with("GET", "http://localhost:9001", "/info")

    async def test_status_distinguishes_worker_failure_from_pending_two_factor(self) -> None:
        for error, expected_status, check_challenge in (
            ("worker_spawn_failed", None, False),
            ("worker_busy", None, True),
            ("worker_busy", "awaiting_2fa", True),
        ):
            with self.subTest(error=error, expected_status=expected_status):
                responses = [httpx.Response(200, json=self.INFO), self.error(error)]
                if check_challenge:
                    responses.append(
                        httpx.Response(202, json=self.CHALLENGE) if expected_status else
                        self.error("no_pending_challenge", 404)
                    )
                with patch.object(server, "_wrapper_request", AsyncMock(side_effect=responses)) as send:
                    if expected_status:
                        status = await server.wrapper_status("http://127.0.0.1:8080")
                        self.assertEqual(status["auth_state"], expected_status)
                        self.assertFalse(status["playback_ready"])
                        self.assertNotIn("private-id", repr(status))
                    else:
                        with self.assertRaises(HTTPException) as raised:
                            await server.wrapper_status("http://127.0.0.1:8080")
                        self.assertEqual(raised.exception.status_code, 503)
                        self.assertIn("worker", raised.exception.detail)
                        self.assertNotIn(error, raised.exception.detail)
                expected_paths = ["/info", "/session"] + (["/session/challenge"] if check_challenge else [])
                self.assertEqual([call.args[2] for call in send.await_args_list], expected_paths)

    async def test_status_only_marks_authenticated_sessions_ready(self) -> None:
        for state in ("logged_out", "expired"):
            with self.subTest(state=state):
                with patch.object(server, "_wrapper_request", AsyncMock(side_effect=[
                    httpx.Response(200, json=self.INFO),
                    httpx.Response(200, json={"state": state, "storefront": ""}),
                ])):
                    status = await server.wrapper_status("http://127.0.0.1:8080")
                self.assertEqual(status["auth_state"], state)
                self.assertTrue(status["compatible"])
                self.assertFalse(status["authenticated"])
                self.assertFalse(status["playback_ready"])

    def test_auth_mode_and_local_address_validation(self) -> None:
        request = DownloadRequest(
            urls=["test"], use_wrapper=True, codec_song="alac", audio_format="mp3",
            wrapper_decrypt_host="legacy.invalid", wrapper_decrypt_port="obsolete",
        )
        self.assertEqual(request.wrapper_url, "http://127.0.0.1:8080")
        self.assertIsNone(request.cookies_path)
        self.assertIsNone(request.audio_format)
        self.assertNotIn("wrapper_decrypt_host", request.model_dump())
        self.assertNotIn("wrapper_decrypt_port", request.model_dump())

        for value in ("http://192.168.1.2", "https://localhost", "http://@localhost", "http://localhost/info"):
            with self.assertRaises(ValidationError):
                DownloadRequest(urls=["test"], use_wrapper=True, wrapper_url=value)
        with self.assertRaises(ValidationError):
            DownloadRequest(urls=["test"], use_wrapper=False, codec_song="alac")
        with self.assertRaises(ValidationError):
            DownloadRequest(urls=["test"], use_wrapper=True, audio_format="alac")
        with self.assertRaises(ValidationError):
            server.WrapperTwoFactorRequest(code="１２３４５６")

    def test_cookie_mode_remains_compatible(self) -> None:
        with tempfile.NamedTemporaryFile() as cookies:
            request = DownloadRequest(urls=["test"], cookies_path=cookies.name)
        self.assertFalse(request.use_wrapper)

    async def test_only_native_downloads_are_advertised_and_legacy_modes_still_work(self) -> None:
        for mode in ({}, {"download_mode": "ytdlp"}, {"download_mode": "nm3u8dlre"}):
            with self.subTest(mode=mode):
                task = DownloadRequest(urls=["test"], use_wrapper=True, **mode)
                self.assertEqual(task.model_dump(mode="json")["download_mode"], "native")
        info = await server.get_api_info()
        self.assertEqual(info.supported_download_modes, [{"value": "native", "label": "NATIVE"}])

    def test_all_alac_tiers_require_wrapper_and_skip_conversion(self) -> None:
        with tempfile.NamedTemporaryFile() as cookies:
            for codec in ("alac", "alac-hires", "alac-lossless"):
                with self.subTest(codec=codec):
                    with self.assertRaisesRegex(ValidationError, "ALAC requires wrapper mode"):
                        DownloadRequest(urls=["test"], codec_song=codec, cookies_path=cookies.name)
                    task = DownloadRequest(urls=["test"], codec_song=codec, use_wrapper=True, audio_format="mp3")
                    self.assertIsNone(task.audio_format)

    async def test_dependency_endpoints_report_only_ffmpeg(self) -> None:
        progress = {"status": "downloading", "progress": 40, "error": ""}
        detected = server.DependencyCheckItem(name="ffmpeg", found=True, path="/custom/ffmpeg")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.app), base_url="http://localhost",
        ) as client:
            with patch.object(server, "_find_executable", return_value=detected) as find:
                check = await client.get("/api/dependencies", params={
                    "ffmpeg_path": "/custom/ffmpeg", "mp4box_path": "/obsolete/MP4Box",
                })
            find.assert_called_once_with("ffmpeg", "/custom/ffmpeg")
            with (
                patch.object(server, "get_progress", return_value={"ffmpeg": progress, "MP4Box": progress}),
                patch.object(server, "find_binary", return_value=None),
            ):
                download = await client.get("/api/dependencies/download-progress")
        self.assertEqual(check.status_code, 200)
        self.assertTrue(check.json()["all_ok"])
        self.assertEqual([item["name"] for item in check.json()["dependencies"]], ["ffmpeg"])
        self.assertEqual(download.json(), {"dependencies": {"ffmpeg": progress}})

    async def test_login_reports_two_factor_without_echoing_challenge_or_credentials(self) -> None:
        request = WrapperLoginRequest(apple_id="person@example.com", password="secret")
        with patch.object(server, "_wrapper_request", AsyncMock(
            return_value=httpx.Response(202, json=self.CHALLENGE),
        )) as send:
            response = await server.wrapper_login(request)

        self.assertEqual(response.status_code, 202)
        self.assertEqual(json.loads(response.body), {"state": "requires_2fa"})
        self.assertEqual(send.await_args.args, ("POST", "http://127.0.0.1:8080", "/session/login"))
        self.assertEqual(send.await_args.kwargs["payload"], {
            "username": "person@example.com", "password": "secret",
        })

    async def test_login_only_accepts_wrappers_authentication_response(self) -> None:
        request = WrapperLoginRequest(apple_id="x", password="secret")
        for status, body in ((200, {"state": "logged_out"}), (202, {"challenge_id": "private-id"})):
            with self.subTest(status=status):
                with (
                    patch.object(server, "_wrapper_request", AsyncMock(
                        return_value=httpx.Response(status, json=body),
                    )),
                    self.assertRaises(HTTPException) as raised,
                ):
                    await server.wrapper_login(request)
                self.assertEqual(raised.exception.status_code, 502)
                self.assertNotIn("private-id", repr(raised.exception.detail))

    async def test_invalid_auth_requests_do_not_echo_credentials(self) -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.app), base_url="http://localhost",
        ) as client:
            for path, payload, private in (
                ("/api/wrapper/login", {"apple_id": "account@example.com", "password": {"value": "private-password"}}, "private-password"),
                ("/api/wrapper/login/2fa", {"code": "12345"}, "12345"),
            ):
                with self.subTest(path=path):
                    response = await client.post(path, json=payload)
                    self.assertEqual(response.status_code, 422)
                    self.assertNotIn(private, response.text)

    async def test_login_failure_exposes_only_fixed_diagnostics(self) -> None:
        request = WrapperLoginRequest(apple_id="person@example.com", password="secret")
        for response, status, reason in (
            (self.error("authentication_failed", 502), 401, "authentication_failed"),
            (self.error("worker_busy"), 503, "worker_busy"),
            (self.error("private-account", 502), 502, None),
            (httpx.Response(502, text="music_user_token=secret"), 502, None),
        ):
            with self.subTest(body=response.content):
                with (
                    patch.object(server, "_wrapper_request", AsyncMock(return_value=response)),
                    self.assertRaises(HTTPException) as raised,
                ):
                    await server.wrapper_login(request)
                self.assertEqual(raised.exception.status_code, status)
                self.assertEqual(raised.exception.detail.get("reason"), reason)
                self.assertNotIn("private-account", repr(raised.exception.detail))
                self.assertNotIn("secret", repr(raised.exception.detail))

    async def test_two_factor_retrieves_and_submits_challenge_at_the_selected_address(self) -> None:
        request = server.WrapperTwoFactorRequest(wrapper_url="http://[::1]:9080", code="012345")
        with patch.object(server, "_wrapper_request", AsyncMock(side_effect=[
            httpx.Response(202, json=self.CHALLENGE),
            httpx.Response(200, json={"state": "authenticated", "storefront": "143441"}),
        ])) as send:
            response = await server.wrapper_login_2fa(request)

        self.assertEqual(response, {"state": "authenticated"})
        self.assertEqual([call.args for call in send.await_args_list], [
            ("GET", "http://[::1]:9080", "/session/challenge"),
            ("POST", "http://[::1]:9080", "/session/challenge"),
        ])
        self.assertEqual(send.await_args.kwargs["payload"], {
            "challenge_id": "private-id", "code": "012345",
        })

    async def test_two_factor_reports_missing_challenge_without_submitting_code(self) -> None:
        with (
            patch.object(server, "_wrapper_request", AsyncMock(
                return_value=self.error("no_pending_challenge", 404),
            )) as send,
            self.assertRaises(HTTPException) as raised,
        ):
            await server.wrapper_login_2fa(server.WrapperTwoFactorRequest(code="012345"))

        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(raised.exception.detail["reason"], "challenge_expired")
        send.assert_awaited_once_with("GET", "http://127.0.0.1:8080", "/session/challenge")

    async def test_logout_closes_upstream_session(self) -> None:
        with patch.object(server, "_wrapper_request", AsyncMock(
            return_value=httpx.Response(200, json={"state": "closed"}),
        )) as send:
            response = await server.wrapper_logout("http://localhost:80")
        self.assertEqual(response, {"state": "logged_out"})
        send.assert_awaited_once_with("POST", "http://localhost:80", "/session/close")

    async def test_unreachable_wrapper_is_reported_as_service_unavailable(self) -> None:
        with (
            patch.object(httpx.AsyncHTTPTransport, "handle_async_request", AsyncMock(
                side_effect=httpx.ConnectError("connection refused"),
            )),
            self.assertRaises(HTTPException) as raised,
        ):
            await server.wrapper_status("http://127.0.0.1:8080")

        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("not reachable", raised.exception.detail)

    async def test_settings_reject_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_file = Path(tmp) / "settings.json"
            with patch.object(server, "SETTINGS_FILE", settings_file):
                with self.assertRaises(HTTPException):
                    await server.save_settings({"password": "secret"})
            self.assertFalse(settings_file.exists())

    async def test_legacy_wrapper_settings_are_migrated_and_custom_urls_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_file = Path(tmp) / "settings.json"
            settings_file.write_text(json.dumps({
                "wrapper_url": " http://127.0.0.1/ ",
                "wrapper_decrypt_host": "obsolete", "wrapper_decrypt_port": "obsolete",
                "download_mode": "nm3u8dlre", "nm3u8dlre_path": "obsolete", "mp4box_path": "obsolete",
                "theme": "dark",
            }))
            with patch.object(server, "SETTINGS_FILE", settings_file):
                response = await server.get_settings()
                self.assertEqual(json.loads(response.body), {
                    "wrapper_url": "http://127.0.0.1:8080", "download_mode": "native", "theme": "dark",
                })
                await server.save_settings({"wrapper_url": "http://127.0.0.1:80", "wrapper_decrypt_port": 10020})

            self.assertEqual(json.loads(settings_file.read_text()), {
                "wrapper_url": "http://127.0.0.1:80", "download_mode": "native", "theme": "dark",
            })

    async def test_old_alac_conversion_setting_is_migrated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_file = Path(tmp) / "settings.json"
            with patch.object(server, "SETTINGS_FILE", settings_file):
                await server.save_settings({"codec_song": "alac-hires", "audio_format": "mp3"})
                response = await server.get_settings()

        self.assertEqual(json.loads(response.body)["audio_format"], "")


class CoreWrapperTests(unittest.IsolatedAsyncioTestCase):
    async def test_wrapper_download_localizes_the_filename_and_reports_aac_fallback(self) -> None:
        api = AsyncMock(spec=AppleMusicApi)
        api.__aenter__.return_value = api
        api.active_subscription = True
        api.get_song.return_value = {"data": [{
            "id": "123", "type": "songs", "attributes": {
                "name": "日本語タイトル", "artistName": "Artist",
                "playParams": {"id": "123", "kind": "song"},
            },
        }]}
        staged_codecs = []

        async def stage_file(downloader, media, directory, *, codec_priority, **_options):
            staged_codecs.extend(codec_priority)
            staged = directory / "media.m4a"
            staged.write_bytes(b"staged song")
            return _PreparedFile(staged, SongCodec.AAC, ("none",))

        for playback in (
            httpx.Response(200, json={"songList": [{"assets": [
                {"metadata": {"itemName": "English Title", "artistName": "Artist"}},
            ]}]}),
            httpx.Response(200, json={"songList": []}),
        ):
            with self.subTest(playback=playback.json()), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                logs, downloads, parses, upstream = [], [], [], []
                staged_codecs.clear()

                async def send(_transport, request):
                    upstream.append((str(request.url), request.url.path))
                    return {
                        "/info": httpx.Response(200, json=WrapperRequestTests.INFO),
                        "/session": httpx.Response(200, json={"state": "authenticated", "storefront": "143441"}),
                        "/playback": playback,
                    }[request.url.path]

                with (
                    patch.dict(os.environ, {"HTTP_PROXY": "unsupported://proxy.invalid:80", "NO_PROXY": "", "no_proxy": ""}),
                    patch.object(httpx.AsyncHTTPTransport, "handle_async_request", send),
                    patch.object(AppleMusicApi, "from_wrapper", return_value=api) as connect,
                    patch.object(Downloader, "_prepare_file", stage_file),
                ):
                    errors = await _download_urls_async(
                        urls=["https://music.apple.com/jp/song/123"],
                        use_wrapper=True, wrapper_url="http://localhost:9080", codec_song=SongCodec.ALAC,
                        language="ja-JP", output_path=root / "music", temp_path=root / "temp",
                        output_layout="flat", no_synced_lyrics=True, log_callback=logs.append,
                        progress_callback=lambda *update: downloads.append(update),
                        parse_progress_callback=parses.append,
                    )

                self.assertEqual(errors, 0, logs)
                self.assertEqual((root / "music" / "日本語タイトル.m4a").read_bytes(), b"staged song")
                self.assertEqual(staged_codecs[:2], [SongCodec.ALAC, SongCodec.AAC])
                self.assertEqual(downloads, [(0, 1), (1, 1)])
                self.assertEqual(parses[-2], {"completed": 1, "total": 1, "current_title": "日本語タイトル"})
                self.assertIsNone(parses[-1])
                self.assertEqual(connect.await_args.kwargs["language"], "ja-JP")
                self.assertEqual([url for url, _ in upstream[:2]], [
                    "http://localhost:9080/info", "http://localhost:9080/session",
                ])
                self.assertIn("/playback", [path for _, path in upstream])
                self.assertTrue(any('ALAC unavailable for "日本語タイトル"; fell back to aac' in line for line in logs))

    async def test_task_manager_forwards_wrapper_url_and_ignores_legacy_decrypt_options(self) -> None:
        manager = TaskManager()
        task = DownloadTask("wrapper-task", {
            "urls": ["https://music.apple.com/test"],
            "use_wrapper": True,
            "wrapper_url": "http://localhost:9080",
            "wrapper_decrypt_host": "localhost",
            "wrapper_decrypt_port": 11020,
        })
        manager._tasks[task.id] = task
        captured: dict = {}

        async def fake_download(**kwargs) -> int:
            captured.update(kwargs)
            return 0

        with patch.object(task_manager_module, "_download_urls_async", fake_download):
            await manager._execute_download(task.id)

        self.assertTrue(captured["use_wrapper"])
        self.assertEqual(captured["wrapper_url"], "http://localhost:9080")
        self.assertNotIn("wrapper_decrypt_host", captured)
        self.assertNotIn("wrapper_decrypt_port", captured)


if __name__ == "__main__":
    unittest.main()
