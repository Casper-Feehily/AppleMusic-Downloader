from __future__ import annotations

import hashlib
import io
import os
import json
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path, PurePosixPath
from unittest.mock import patch

import httpx

from amdl.wrapper_setup import (
    APPLE_BUILD,
    APPLE_PACKAGE,
    APPLE_VERSION,
    ARCH,
    SetupBusy,
    SetupError,
    WrapperSetupManager,
    _extract_source,
    find_bundles,
    inspect_bundle,
)


def _wrapper_info(version: str) -> dict:
    return {
        "version": version,
        "protocol_version": 1,
        "context_format": "temari",
        "profile": "apple-music-1109-arm64-v8a",
        "architecture": "arm64-v8a",
        "linux_architecture": "aarch64",
        "context_supported": True,
        "decryption": "client_side",
        "features": ["session", "two_factor", "credentials", "playback", "context"],
    }


def _write_apkm(path: Path, libs: dict[str, bytes], *, version: str = APPLE_VERSION, arches=None, metadata=True) -> None:
    apk_data = io.BytesIO()
    with zipfile.ZipFile(apk_data, "w") as apk:
        for name, data in libs.items():
            apk.writestr(f"lib/{ARCH}/{name}", data)
    info = {
        "pname": APPLE_PACKAGE,
        "release_version": version,
        "versioncode": APPLE_BUILD,
        "arches": arches if arches is not None else [ARCH],
    }
    with zipfile.ZipFile(path, "w") as apkm:
        if metadata:
            apkm.writestr("info.json", json.dumps(info))
        apkm.writestr("base.apk", apk_data.getvalue())
        apkm.writestr("split_config.arm64_v8a.apk", apk_data.getvalue())


class BundleTests(unittest.TestCase):
    def test_unreadable_downloads_keeps_manual_selection_available(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(Path, "iterdir", side_effect=PermissionError("Downloads access denied")):
                self.assertEqual(find_bundles(root), [])

    def test_case_insensitive_scan_returns_each_file_once(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = root / "music.apkm"
            _write_apkm(package, {"libandroidappmusic.so": b"apple"})
            self.assertEqual(find_bundles(root), [package])

    def test_mixed_case_extensions_are_found_without_extra_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packages = [root / name for name in ("one.apkm", "two.ApKm", "three.APKM")]
            for package in packages:
                _write_apkm(package, {"libandroidappmusic.so": b"apple"})
            (root / "folder.apkm").mkdir()
            (root / "ignored.apk").write_bytes(b"not an apkm")
            self.assertEqual(find_bundles(root), sorted(packages))

    def test_matching_apkm_is_found(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            package = Path(temp) / "music.apkm"
            _write_apkm(package, {"libandroidappmusic.so": b"apple"})
            self.assertEqual(find_bundles(Path(temp)), [package])

    def test_apkm_without_provider_metadata_reaches_upstream_validation(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            package = Path(temp) / "music.apkm"
            _write_apkm(package, {"libandroidappmusic.so": b"apple"}, metadata=False)
            self.assertTrue(inspect_bundle(package)["compatible"])

    def test_standalone_apk_requires_the_upstream_arm64_library_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            package = Path(temp) / "music.apk"
            with zipfile.ZipFile(package, "w") as apk:
                apk.writestr("lib/arm64/libandroidappmusic.so", b"apple")
            with self.assertRaisesRegex(SetupError, "ARM64"):
                inspect_bundle(package)
            with zipfile.ZipFile(package, "w") as apk:
                apk.writestr("lib/arm64-v8a/libandroidappmusic.so", b"apple")
            self.assertEqual(inspect_bundle(package)["kind"], "apk")

    def test_wrong_version_and_missing_arm64_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            wrong = root / "wrong.apkm"
            _write_apkm(wrong, {"libandroidappmusic.so": b"x"}, version="4.0")
            with self.assertRaisesRegex(SetupError, "3.6.0-beta"):
                inspect_bundle(wrong)
            no_arm = root / "no-arm.apkm"
            _write_apkm(no_arm, {"libandroidappmusic.so": b"x"}, arches=["x86_64"])
            with self.assertRaises(SetupError):
                inspect_bundle(no_arm)

    def test_multiple_candidates_require_selection(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ("one.apkm", "two.apkm"):
                _write_apkm(root / name, {"libandroidappmusic.so": b"x"})
            self.assertEqual(len(find_bundles(root)), 2)

    def test_malicious_zip_path_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            malicious = root / "malicious.apkm"
            with zipfile.ZipFile(malicious, "w") as archive:
                archive.writestr("../outside", b"no")
                archive.writestr("info.json", "{}")
            with self.assertRaisesRegex(SetupError, "unsafe path"):
                inspect_bundle(malicious)

    def test_source_tar_path_traversal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "source.tar.gz"
            with tarfile.open(archive, "w:gz") as tf:
                data = b"bad"
                member = tarfile.TarInfo("wrapper/../../outside")
                member.size = len(data)
                tf.addfile(member, io.BytesIO(data))
            with self.assertRaisesRegex(SetupError, "unsafe path"):
                _extract_source(archive, root / "out")


class ManagerTests(unittest.TestCase):
    def test_concurrent_start_is_rejected(self) -> None:
        manager = WrapperSetupManager()
        manager._running = True
        with self.assertRaises(SetupBusy):
            manager.start()

    def test_retry_clears_previous_confirmation(self) -> None:
        manager = WrapperSetupManager()
        manager._state["requires_confirmation"] = True
        with patch("amdl.wrapper_setup.threading.Thread"):
            state = manager.start()
        self.assertFalse(state["requires_confirmation"])

    def test_existing_compatible_wrapper_is_reused(self) -> None:
        manager = WrapperSetupManager()
        probe = {"version": "1.0.0", "compatible": True, "playback_ready": True}
        with (
            patch("amdl.wrapper_setup.platform.system", return_value="Darwin"),
            patch("amdl.wrapper_setup.platform.machine", return_value="arm64"),
            patch.object(manager, "_ensure_docker", return_value=Path("/docker")),
            patch.object(manager, "_select_bundle", side_effect=AssertionError("unnecessary APK selection")),
            patch.object(manager, "_probe", return_value=probe),
            patch.object(manager, "_log"),
        ):
            manager._running = True
            manager._setup(None, False)
        self.assertEqual(manager._state["phase"], "ready")

    def test_incompatible_container_requires_confirmation(self) -> None:
        manager = WrapperSetupManager()
        with (
            patch("amdl.wrapper_setup.platform.system", return_value="Darwin"),
            patch("amdl.wrapper_setup.platform.machine", return_value="arm64"),
            patch.object(manager, "_ensure_docker", return_value=Path("/docker")),
            patch.object(manager, "_select_bundle", side_effect=AssertionError("unnecessary APK selection")),
            patch.object(manager, "_probe", return_value=None),
            patch.object(manager, "_containers", return_value=[{"name": "wrapper-v2", "status": "Up", "ports": "0.0.0.0:80->80/tcp"}]),
            patch.object(manager, "_log"),
        ):
            manager._running = True
            manager._setup(None, False)
        self.assertEqual(manager._state["phase"], "error")
        self.assertTrue(manager._state["requires_confirmation"])
        self.assertNotIn("music.apkm", manager._state["error"])

    def test_missing_docker_error_is_safe(self) -> None:
        manager = WrapperSetupManager()
        with (
            patch("amdl.wrapper_setup.platform.system", return_value="Darwin"),
            patch("amdl.wrapper_setup.platform.machine", return_value="arm64"),
            patch.object(manager, "_probe", return_value=None),
            patch.object(manager, "_ensure_docker", side_effect=SetupError("Docker Desktop is not installed")),
            patch.object(manager, "_log"),
        ):
            manager._running = True
            manager._setup(None, False)
        self.assertEqual(manager._state["phase"], "error")
        self.assertEqual(manager._state["error"], "Docker Desktop is not installed")

    def test_non_wrapper_port_conflict_is_reported(self) -> None:
        manager = WrapperSetupManager()
        with (
            patch("amdl.wrapper_setup.platform.system", return_value="Darwin"),
            patch("amdl.wrapper_setup.platform.machine", return_value="arm64"),
            patch("amdl.wrapper_setup._port_available", return_value=False),
            patch.object(manager, "_ensure_docker", return_value=Path("/docker")),
            patch.object(manager, "_select_bundle", side_effect=AssertionError("unnecessary APK selection")),
            patch.object(manager, "_probe", return_value=None),
            patch.object(manager, "_containers", return_value=[]),
            patch.object(manager, "_log"),
        ):
            manager._running = True
            manager._setup(None, False)
        self.assertIn("8080", manager._state["error"])


    def test_probe_checks_version_and_native_session_without_retaining_session_details(self) -> None:
        for version, session, ready in (
            ("1.0.0", httpx.Response(200, json={"state": "logged_out", "operations": 0}), True),
            ("1.0.1", httpx.Response(200, json={"state": "authenticated", "storefront": "private"}), True),
            ("1.0.1", httpx.Response(503, json={"error": "worker_unavailable"}), False),
            ("1.0.1", httpx.Response(200, json={"state": "unexpected"}), False),
        ):
            with self.subTest(version=version, session=session), patch("amdl.wrapper_setup.httpx.Client") as client:
                get = client.return_value.__enter__.return_value.get
                get.side_effect = [
                    httpx.Response(200, json=_wrapper_info(version),
                                   request=httpx.Request("GET", "http://127.0.0.1:8080/info")),
                    session,
                ]
                session.request = httpx.Request("GET", "http://127.0.0.1:8080/session")
                self.assertEqual(WrapperSetupManager._probe(), {
                    "version": version, "compatible": True, "playback_ready": ready,
                })
                self.assertEqual([call.args[0] for call in get.call_args_list],
                                 ["http://127.0.0.1:8080/info", "http://127.0.0.1:8080/session"])
                self.assertFalse(client.call_args.kwargs["trust_env"])

    def test_unsupported_wrapper_version_is_not_reused(self) -> None:
        with patch("amdl.wrapper_setup.httpx.Client") as client:
            get = client.return_value.__enter__.return_value.get
            get.return_value = httpx.Response(
                200, json=_wrapper_info("0.0.2"),
                request=httpx.Request("GET", "http://127.0.0.1:8080/info"),
            )
            self.assertEqual(WrapperSetupManager._probe(), {
                "version": "0.0.2", "compatible": False, "playback_ready": False,
            })
            self.assertEqual(get.call_count, 1)

    def test_build_uses_only_the_private_package_context(self) -> None:
        manager = WrapperSetupManager()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            package = root / "music.apkm"
            package.write_bytes(b"fixture")

            def run_docker(docker, args, timeout):
                self.assertEqual(args[0], "build")
                self.assertIn("linux/arm64", args)
                self.assertIn("amdl-wrapper-v2:1.0.1", args)
                self.assertEqual(args[-1], str(source))
                context = Path(args[args.index("--build-context") + 1].split("apple_apk=", 1)[1])
                self.assertEqual(list(context.iterdir()), [context / "AppleMusic.package"])
                self.assertEqual((context / "AppleMusic.package").read_bytes(), b"fixture")
                self.assertIn("APPLE_APK_SHA256=" + hashlib.sha256(b"fixture").hexdigest(), args)
                self.assertEqual(list(source.iterdir()), [])
                contexts.append(context)

            contexts = []
            with (
                patch("amdl.wrapper_setup.SOURCE_DIR", source),
                patch.object(manager, "_run_docker", side_effect=run_docker),
            ):
                manager._build_image(Path("/docker"), package)
            self.assertFalse(contexts[0].exists())


    def test_build_command_cannot_follow_remote_docker_overrides(self) -> None:
        docker = PurePosixPath("/docker")
        socket_path = PurePosixPath("/docker.sock")
        remote = {"DOCKER_HOST": "ssh://remote", "DOCKER_CONTEXT": "remote",
                  "BUILDX_BUILDER": "remote", "BUILDKIT_HOST": "tcp://remote"}
        with (
            patch.dict(os.environ, remote),
            patch.object(WrapperSetupManager, "_docker_socket", return_value=socket_path),
            patch("amdl.wrapper_setup.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run,
        ):
            WrapperSetupManager()._run_docker(docker, ["build"])
        self.assertEqual(run.call_args.args[0], ["/docker", "--host", "unix:///docker.sock", "build"])
        env = run.call_args.kwargs["env"]
        self.assertFalse(remote.keys() & env.keys())
        self.assertEqual(env["DOCKER_BUILDKIT"], "1")

    def _run_install(self, *, fail_build=False, fail_readiness=False, conflicts=False, replaced_during_build=False):
        manager = WrapperSetupManager()
        commands = []
        old = {"id": "old-id", "name": "wrapper-v2", "status": "Up", "ports": "0.0.0.0:80->80/tcp"}
        containers = [old]
        if conflicts:
            containers.append({
                "id": "other-id", "name": "web", "status": "Up", "ports": "127.0.0.1:8080->80/tcp",
            })

        def run_docker(_docker, args, timeout=30):
            commands.append(args)
            if args[0] == "create":
                return subprocess.CompletedProcess(args, 0, stdout="new-id\n")
            return subprocess.CompletedProcess(args, 0, stdout="")

        def probe():
            if not fail_readiness and ["start", "new-id"] in commands:
                return {"version": "1.0.1", "compatible": True, "playback_ready": True}
            return None

        updated = [{**old, "id": "replacement-id"}] if replaced_during_build else containers
        with (
            patch("amdl.wrapper_setup.platform.system", return_value="Darwin"),
            patch("amdl.wrapper_setup.platform.machine", return_value="arm64"),
            patch("amdl.wrapper_setup._port_available", return_value=True),
            patch("amdl.wrapper_setup.time.sleep"),
            patch.object(manager, "_ensure_docker", return_value=Path("/docker")),
            patch.object(manager, "_select_bundle", return_value=Path("music.apkm")),
            patch.object(manager, "_probe", side_effect=probe),
            patch.object(manager, "_containers", side_effect=[containers, updated]),
            patch.object(manager, "_download_source"),
            patch.object(manager, "_run_docker", side_effect=run_docker),
            patch.object(manager, "_log"),
            patch.object(manager, "_build_image",
                         side_effect=SetupError("test build failed") if fail_build else None),
        ):
            manager._setup(None, True)
        return manager._state, commands

    def test_failed_build_leaves_old_wrapper_running(self) -> None:
        state, commands = self._run_install(fail_build=True)
        self.assertEqual(state["phase"], "error")
        self.assertEqual(commands, [])

    def test_replacement_preserves_old_container_and_reuses_session_volume(self) -> None:
        state, commands = self._run_install()
        self.assertEqual(state["phase"], "ready")
        self.assertEqual([args[0] for args in commands], ["stop", "rename", "create", "start"])
        self.assertEqual(commands[0], ["stop", "old-id"])
        self.assertTrue(commands[1][2].startswith("wrapper-v2-backup-"))
        create = commands[2]
        self.assertEqual(create[create.index("-p") + 1], "127.0.0.1:8080:80")
        self.assertEqual(create.count("-p"), 1)
        self.assertIn("--read-only", create)
        self.assertIn("--init", create)
        self.assertIn("ALL", create)
        self.assertIn("1000:1000", create)
        self.assertIn("amdl-wrapper-v2-1.0.0-data:/srv/wrapper/rootfs/data/data/com.apple.android.music/files",
                      create)
        self.assertEqual(create[-1], "amdl-wrapper-v2:1.0.1")

    def test_failed_startup_rolls_back_without_removing_sessions(self) -> None:
        state, commands = self._run_install(fail_readiness=True)
        self.assertEqual(state["phase"], "error")
        self.assertEqual(commands[-3:], [
            ["rm", "-f", "new-id"], ["rename", "old-id", "wrapper-v2"], ["start", "old-id"],
        ])

    def test_replacement_confirmation_does_not_follow_a_changed_container(self) -> None:
        state, commands = self._run_install(replaced_during_build=True)
        self.assertEqual(state["phase"], "error")
        self.assertTrue(state["requires_confirmation"])
        self.assertEqual(commands, [])

    def test_confirmation_does_not_authorize_touching_unrelated_port_owner(self) -> None:
        state, commands = self._run_install(conflicts=True)
        self.assertEqual(state["phase"], "error")
        self.assertIn("8080", state["error"])
        self.assertEqual(commands, [])


if __name__ == "__main__":
    unittest.main()
