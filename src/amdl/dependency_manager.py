"""Auto-download and manage platform-specific FFmpeg binaries.

Binaries are stored in <app_root>/bin/ and auto-downloaded when missing.
Download URLs point to well-known static builds — no build tools needed.
"""

from __future__ import annotations

import io
import json
import logging
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import zipfile
from pathlib import Path
from typing import Callable

import httpx

logger = logging.getLogger("amdl.dep_mgr")

# ── Windows: hide cmd window for subprocess calls ───────────
if sys.platform == "win32":
    _SUBPROCESS_FLAGS = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
else:
    _SUBPROCESS_FLAGS = 0

# ── paths ────────────────────────────────────────────────────
# BASE_DIR — project root (dev) or _MEIPASS (frozen, read-only).
# _DATA_DIR — writable persistent data directory.
# BIN_DIR   — where downloaded binaries live.

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _get_data_dir() -> Path:
    """Return a writable data directory persistent across runs.

    - PyInstaller bundle: uses OS-specific app data dir (read-write).
    - Development / pip install: uses the project root (BASE_DIR).
    """
    if getattr(sys, "frozen", False):
        app = "AppleMusicDownloader"
        if sys.platform == "win32":
            return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / app
        elif sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / app
        else:
            return Path.home() / ".local" / "share" / app
    return BASE_DIR


_DATA_DIR = _get_data_dir()
BIN_DIR = _DATA_DIR / "bin"


# Public alias — used by server.py for settings / temp
DATA_DIR = _DATA_DIR

_SYSTEM_BIN_DIRS: list[str] = [
    "/opt/homebrew/bin",
    "/opt/homebrew/sbin",
    "/usr/local/bin",
    "/usr/local/sbin",
    "/home/linuxbrew/.linuxbrew/bin",
]


def _init_env_path() -> None:
    """Expose downloaded, bundled and Homebrew binaries to child processes."""
    current_paths = os.environ.get("PATH", "").split(os.pathsep)
    paths_to_add = [str(BIN_DIR)]
    bundle = _bundle_dir()
    if bundle:
        paths_to_add.append(str(bundle / "bin"))
    if sys.platform != "win32":
        for p in _SYSTEM_BIN_DIRS:
            if Path(p).is_dir() and p not in current_paths:
                paths_to_add.append(p)
    new_paths = [p for p in paths_to_add if p not in current_paths]
    if new_paths:
        os.environ["PATH"] = os.pathsep.join(new_paths) + os.pathsep + os.environ.get("PATH", "")


# ── helpers ──────────────────────────────────────────────────

def _os() -> str:
    s = platform.system().lower()
    if s == "darwin":
        return "macos"
    if s == "windows":
        return "windows"
    return "linux"


def _exe(name: str) -> str:
    return f"{name}.exe" if _os() == "windows" else name


def _ensure_bin_dir() -> Path:
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    return BIN_DIR


def _make_executable(path: Path) -> None:
    if _os() != "windows":
        st = path.stat()
        path.chmod(st.st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


# ── dependency definitions ───────────────────────────────────

class DependencyDef:
    """Describes one binary: how to detect, where to download."""

    __slots__ = ("name", "exe_name", "download_urls", "archive_type", "extract_filter")

    def __init__(
        self,
        name: str,
        exe_name: str,
        download_urls: list[str],
        archive_type: str = "zip",
        extract_filter: Callable[[str], bool] | None = None,
    ) -> None:
        self.name = name
        self.exe_name = exe_name
        self.download_urls = download_urls
        self.archive_type = archive_type
        self.extract_filter = extract_filter


# ── PyInstaller / frozen detection ──────────────────────────
def _is_frozen() -> bool:
    """Are we running inside a PyInstaller bundle?"""
    return getattr(sys, "frozen", False)


def _bundle_dir() -> Path | None:
    """Return the PyInstaller _MEIPASS / sys.executable parent dir."""
    if _is_frozen():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return None


_init_env_path()


# ── URL builders per platform ────────────────────────────────

_FFMPEG_RELEASE = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest"


def _ffmpeg_urls() -> list[str]:
    os_ = _os()
    if os_ in ("macos", "windows"):
        # Desktop releases bundle a pinned ffmpeg-static binary.  Do not fall
        # back to BtbN here: it has no macOS assets and "latest" is unpinned.
        return []
    return [f"{_FFMPEG_RELEASE}/ffmpeg-master-latest-linux64-gpl.tar.xz"]


def find_system_binary(name: str) -> str | None:
    """Resolve PATH and the standard Homebrew prefixes used by Finder apps."""
    found = shutil.which(_exe(name))
    if found:
        return found
    if _os() != "windows":
        for prefix in _SYSTEM_BIN_DIRS:
            candidate = Path(prefix) / _exe(name)
            if candidate.is_file():
                return str(candidate)
    return None


def _ffmpeg_filter(path: str) -> bool:
    name = Path(path).name
    return name == _exe("ffmpeg") or name == _exe("ffprobe")


# ── known deps ───────────────────────────────────────────────

def _get_defs() -> list[DependencyDef]:
    """Return list of dependency definitions, best-effort per platform."""
    os_ = _os()
    return [
        DependencyDef(
            name="ffmpeg",
            exe_name=_exe("ffmpeg"),
            download_urls=_ffmpeg_urls(),
            archive_type="zip" if os_ != "linux" else "tarxz",
            extract_filter=_ffmpeg_filter,
        ),
    ]


# ── winget support (Windows only) ────────────────────────────

_WINGET_PACKAGES: dict[str, str] = {
    "ffmpeg": "Gyan.FFmpeg",
}


def _winget_available() -> bool:
    """Check if winget CLI is available on this system."""
    if _os() != "windows":
        return False
    try:
        subprocess.run(
            ["winget", "--version"],
            capture_output=True,
            timeout=10,
            creationflags=_SUBPROCESS_FLAGS,
        )
        return True
    except Exception:
        return False


def _try_winget_install(name: str) -> bool:
    """Try to install a dependency via winget.

    Returns True if the binary is now findable in PATH after install.
    """
    pkg_id = _WINGET_PACKAGES.get(name)
    if not pkg_id:
        return False

    logger.info("Attempting winget install for %s (%s) …", name, pkg_id)
    _progress.update(name, "winget", 0)

    try:
        # ── check if already installed ──
        check = subprocess.run(
            ["winget", "list", "--exact", "--id", pkg_id, "--accept-source-agreements"],
            capture_output=True, text=True, timeout=30,
            creationflags=_SUBPROCESS_FLAGS,
        )
        if pkg_id.lower() in check.stdout.lower():
            logger.info("%s already installed via winget, skipping", name)
            _progress.update(name, "ok", 100)
            return True

        # ── install (user scope — no admin needed) ──
        result = subprocess.run(
            [
                "winget", "install", "--exact", "--id", pkg_id,
                "--scope", "user",
                "--silent", "--accept-package-agreements",
                "--accept-source-agreements", "--disable-interactivity",
            ],
            capture_output=True, text=True, timeout=120,
            creationflags=_SUBPROCESS_FLAGS,
        )

        if result.returncode == 0:
            _progress.update(name, "ok", 100)
            logger.info("winget installed %s successfully", name)
            return True

        # winget may return 0 even if it thinks it's done but return 0 for
        # "already installed" — we already handled that above with winget list.
        # Non-zero exit means installation failed.
        logger.warning("winget install for %s failed (exit %d): %s",
                       name, result.returncode, result.stderr[:200])
        _progress.update(name, "error", 0, f"winget failed (exit {result.returncode})")
        return False

    except subprocess.TimeoutExpired:
        logger.warning("winget install for %s timed out", name)
        _progress.update(name, "error", 0, "winget timed out")
        return False
    except Exception as e:
        logger.warning("winget install for %s error: %s", name, e)
        _progress.update(name, "error", 0, str(e))
        return False


# ── download engine ──────────────────────────────────────────

class DownloadProgress:
    """Tracks download progress across all dependencies."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._status: dict[str, dict] = {}  # name → {status, progress, error}

    def update(self, name: str, status: str, progress: float = 0, error: str = "") -> None:
        with self._lock:
            self._status[name] = {"status": status, "progress": progress, "error": error}

    def get(self) -> dict:
        with self._lock:
            return dict(self._status)

    def all_done(self) -> bool:
        with self._lock:
            if not self._status:
                return True
            return all(
                s["status"] in ("ok", "skipped", "error")
                for s in self._status.values()
            )


_progress = DownloadProgress()


def get_progress() -> dict:
    """Get current download progress (thread-safe)."""
    return _progress.get()


# ── download + extract ───────────────────────────────────────

class _DownloadReport:
    def __init__(self, ok: bool, bin_path: Path | None = None, error: str = "") -> None:
        self.ok = ok
        self.bin_path = bin_path
        self.error = error


def _download_and_extract(dep: DependencyDef) -> _DownloadReport:
    """Try each URL in dep.download_urls until one works."""
    exe_name = dep.exe_name
    dest = _ensure_bin_dir() / exe_name

    if dest.exists():
        logger.info("%s already exists at %s, skipping download", dep.name, dest)
        return _DownloadReport(True, dest)

    for url in dep.download_urls:
        logger.info("Downloading %s from %s …", dep.name, url)
        _progress.update(dep.name, "downloading", 0)

        try:
            with httpx.Client(
                follow_redirects=True,
                timeout=120.0,
                headers={"User-Agent": "amdl/2.0"},
            ) as client:
                with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    total = int(resp.headers.get("Content-Length", 0))
                    buf = io.BytesIO()
                    downloaded = 0
                    for chunk in resp.iter_bytes(64 * 1024):
                        buf.write(chunk)
                        downloaded += len(chunk)
                        if total:
                            _progress.update(dep.name, "downloading", min(downloaded / total * 100, 99))

            _progress.update(dep.name, "extracting", 90)
            data = buf.getvalue()

            if dep.archive_type == "zip":
                _extract_from_zip(data, dep, dest)
            elif dep.archive_type in ("targz", "tarxz"):
                _extract_from_tar(data, dep, dest)
            elif dep.archive_type == "dmg":
                return _DownloadReport(False, error=f"DMG extraction not supported: {url}")
            else:
                dest.write_bytes(data)
                _make_executable(dest)

            if dest.exists():
                _progress.update(dep.name, "ok", 100)
                logger.info("Downloaded %s → %s", dep.name, dest)
                return _DownloadReport(True, dest)

        except Exception as e:
            logger.warning("Failed to download from %s: %s", url, e)
            _progress.update(dep.name, "downloading", 0, f"Retrying… ({type(e).__name__})")
            continue  # try next URL

    _progress.update(dep.name, "error", 0, "All download sources failed")
    return _DownloadReport(False, error="All download sources failed")


def _extract_from_zip(data: bytes, dep: DependencyDef, dest: Path) -> None:
    """Extract a member from a zip archive."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for name in zf.namelist():
            p = Path(name)
            if name.endswith("/"):
                continue
            if dep.extract_filter and dep.extract_filter(name):
                member = zf.read(name)
                dest.write_bytes(member)
                _make_executable(dest)
                return
            # fallback: match by filename
            if p.name == dep.exe_name:
                member = zf.read(name)
                dest.write_bytes(member)
                _make_executable(dest)
                return


def _extract_from_tar(data: bytes, dep: DependencyDef, dest: Path, mode: str = "r:gz") -> None:
    """Extract a member from a tar archive."""
    if dep.archive_type == "tarxz":
        mode = "r:xz"
    with tarfile.open(fileobj=io.BytesIO(data), mode=mode) as tf:
        for member in tf.getmembers():
            if member.isdir():
                continue
            if dep.extract_filter and dep.extract_filter(member.name):
                tf.extract(member, path=dest.parent)
                extracted = dest.parent / member.name
                if extracted != dest:
                    extracted.rename(dest)
                _make_executable(dest)
                return
            if Path(member.name).name == dep.exe_name:
                tf.extract(member, path=dest.parent)
                extracted = dest.parent / member.name
                if extracted != dest:
                    extracted.rename(dest)
                _make_executable(dest)
                return


# ── public API ───────────────────────────────────────────────

def find_bundled(name: str) -> Path | None:
    """Look for a binary in BIN_DIR or inside a PyInstaller bundle."""
    exe = _exe(name)

    # 1) BIN_DIR (auto-downloaded or runtime-placed)
    p = BIN_DIR / exe
    if p.exists():
        return p

    # 2) PyInstaller bundle (_MEIPASS/bin/)
    bd = _bundle_dir()
    if bd:
        p = bd / "bin" / exe
        if p.exists():
            return p

    return None


def _get_custom_binary_path(name: str) -> str | None:
    """Read a configured executable from settings.json."""
    key = {
        "ffmpeg": "ffmpeg_path",
    }.get(name)
    if key is None:
        return None

    for settings_path in dict.fromkeys((DATA_DIR / "settings.json", BASE_DIR / "settings.json")):
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        value = settings.get(key) if isinstance(settings, dict) else None
        if isinstance(value, str) and value.strip() not in ("", name):
            return value.strip()
    return None


def find_binary(name: str, custom_path: str | None = None) -> str | None:
    """Resolve a configured path, an app binary, or a system installation."""
    if custom_path and custom_path != name:
        return shutil.which(os.path.expanduser(custom_path))
    target = _get_custom_binary_path(name)
    if target:
        configured = shutil.which(os.path.expanduser(target))
        if configured:
            return configured

    bundled = find_bundled(name)
    if bundled is not None:
        return str(bundled)
    return find_system_binary(name)


def ensure_dependencies_async() -> None:
    """Check and download missing dependencies in a background thread."""
    thread = threading.Thread(target=_ensure_dependencies_sync, daemon=True)
    thread.start()


def _ensure_dependencies_sync() -> None:
    """Synchronous dependency check & download."""
    _ensure_bin_dir()
    use_winget = _os() == "windows" and _winget_available()
    for dep in _get_defs():
        name = dep.name
        if find_binary(name):
            _progress.update(name, "ok", 100)
            logger.info("%s found and ready", name)
            continue
        if not dep.download_urls:
            _progress.update(name, "error", 0, "Bundled binary is missing")
            logger.warning("No safe runtime download is configured for %s", name)
            continue
        if use_winget and _try_winget_install(name):
            continue
        result = _download_and_extract(dep)
        if not result.ok:
            logger.warning("Auto-download failed for %s: %s", name, result.error)
