from unittest import TestCase
from unittest.mock import patch

from pathlib import Path

from amdl.dependency_manager import _ffmpeg_urls, _get_defs, find_system_binary


class DependencyManagerTests(TestCase):
    def test_desktop_ffmpeg_has_no_runtime_download(self) -> None:
        for system in ("macos", "windows"):
            with patch("amdl.dependency_manager._os", return_value=system):
                self.assertEqual(_ffmpeg_urls(), [])

    def test_macos_finds_homebrew_outside_path(self) -> None:
        with (
            patch("amdl.dependency_manager._os", return_value="macos"),
            patch("amdl.dependency_manager.shutil.which", return_value=None),
            patch.object(Path, "is_file", side_effect=[True]),
        ):
            self.assertEqual(find_system_binary("ffmpeg"), str(Path("/opt/homebrew/bin/ffmpeg")))

    def test_only_ffmpeg_is_required_by_the_native_streamer(self) -> None:
        self.assertEqual([dependency.name for dependency in _get_defs()], ["ffmpeg"])
