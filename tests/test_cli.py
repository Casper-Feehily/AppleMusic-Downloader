from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from amdl import cli as cli_module


PLAYLIST_URL = (
    "https://music.apple.com/us/playlist/test/"
    "pl.1234567890abcdef1234567890abcdef"
)


class CliRoutingTests(unittest.TestCase):
    def test_legacy_wrapper_arguments_use_gamdl4_rip_and_keep_flat_layout(self) -> None:
        from gamdl.cli.commands import runner
        from gamdl.download import Tags

        original_formatter = runner._formatter

        with TemporaryDirectory() as directory:
            async def run_rip(options):
                self.assertEqual(options.auth_mode, "wrapper")
                self.assertEqual(options.wrapper_url, "http://127.0.0.1:8080")
                self.assertEqual(options.urls, (PLAYLIST_URL,))
                self.assertEqual(options.song_codec_priority, ("alac", "aac"))
                paths = runner._formatter(options)
                tags = Tags(title="Same", artist="Artist", album="Album")
                for identity, name in (("1", "Same.m4a"), ("2", "Same（1）.m4a")):
                    media = SimpleNamespace(type="songs", id=identity)
                    path = paths.get_media_path(media, tags, extension=".m4a")
                    self.assertEqual(path, Path(directory) / name)
                return 0

            with patch.object(runner, "run_rip", run_rip):
                cli_module._passthrough_to_gamdl([
                    "--no-config", "--use-wrapper",
                    "--wrapper-url", "http://127.0.0.1:8080",
                    "--wrapper-decrypt-port", "10020",
                    "--song-codec-priority", "alac,aac", "-o", directory,
                    "--output-layout", "flat", PLAYLIST_URL,
                ])

        self.assertIs(runner._formatter, original_formatter)

    def test_passthrough_restores_upstream_after_exception(self) -> None:
        from gamdl.cli.commands import runner
        from gamdl.cli.main import main as upstream

        formatter = runner._formatter
        command = upstream.commands["rip"]
        argv = sys.argv
        with patch.object(runner, "run_rip", side_effect=RuntimeError("test failure")):
            with self.assertRaisesRegex(RuntimeError, "test failure"):
                cli_module._passthrough_to_gamdl(["--no-config", PLAYLIST_URL])
        self.assertIs(runner._formatter, formatter)
        self.assertIs(upstream.commands["rip"], command)
        self.assertIs(sys.argv, argv)

    def test_gamdl_arguments_are_forwarded_unchanged(self) -> None:
        invocations = [
            [PLAYLIST_URL],
            ["-c", "/tmp/cookies.txt", PLAYLIST_URL],
            ["-c", "/tmp/cookies.txt", "-o", "/tmp/music", PLAYLIST_URL],
            [
                "--use-wrapper",
                "--wrapper-url", "http://127.0.0.1:8080",
                "--wrapper-decrypt-host", "localhost",
                "--wrapper-decrypt-port", "11020",
                "--song-codec-priority", "alac,aac-web",
                PLAYLIST_URL,
            ],
        ]

        for args in invocations:
            with self.subTest(args=args):
                with (
                    patch.object(sys, "argv", ["amdl", *args]),
                    patch.object(cli_module, "_passthrough_to_gamdl") as passthrough,
                ):
                    cli_module.main()

                passthrough.assert_called_once_with(args)

    def test_local_commands_are_not_forwarded(self) -> None:
        for command in ("server", "desktop", "--version"):
            with self.subTest(command=command):
                with (
                    patch.object(sys, "argv", ["amdl", command]),
                    patch.object(cli_module, "cli") as local_cli,
                    patch.object(cli_module, "_passthrough_to_gamdl") as passthrough,
                ):
                    cli_module.main()

                local_cli.assert_called_once_with(
                    args=[command], standalone_mode=False
                )
                passthrough.assert_not_called()

    def test_help_is_not_forwarded(self) -> None:
        with (
            patch.object(sys, "argv", ["amdl", "--help"]),
            patch.object(cli_module.click, "echo") as echo,
            patch.object(cli_module, "_passthrough_to_gamdl") as passthrough,
        ):
            cli_module.main()

        echo.assert_called_once_with(cli_module._HELP)
        passthrough.assert_not_called()


if __name__ == "__main__":
    unittest.main()
