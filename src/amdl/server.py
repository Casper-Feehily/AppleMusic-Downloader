from __future__ import annotations

import json
import asyncio
import logging
import os
import re
import socket
import sys
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

# ── Windows: ensure anyio uses asyncio backend ──────────────
if sys.platform == "win32":
    os.environ.setdefault("ANYIO_BACKEND", "asyncio")

import httpx
from gamdl.api import GamdlApiResponseError, WrapperApi
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import AliasChoices, BaseModel, Field, SecretStr, ValidationInfo, field_validator, model_validator

from amdl.enums import (
    CoverFormat,
    DownloadMode,
    MusicVideoCodec,
    SongCodec,
    SyncedLyricsFormat,
    UploadedVideoQuality,
)
from amdl import __version__
from amdl.converter import _AUDIO_PRESETS, _VIDEO_PRESETS
from amdl.output_layout import OutputLayout
from amdl.task_manager import TaskStatus, get_task_manager
from amdl.dependency_manager import (
    DATA_DIR,
    _SUBPROCESS_FLAGS,
    ensure_dependencies_async,
    find_binary,
    get_progress,
)

logger = logging.getLogger("amdl.server")

# ── Path resolution（兼容 PyInstaller 打包） ───────────────
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys._MEIPASS)  # type: ignore[attr-defined]  (只读)
    FRONTEND_OUT = BASE_DIR / "frontend_out"
else:
    BASE_DIR = Path(__file__).resolve().parent.parent.parent
    FRONTEND_OUT = BASE_DIR / "src" / "frontend" / "out"

# DATA_DIR / TEMP_DIR / SETTINGS_FILE — 统一从 dependency_manager 获取
TEMP_DIR = DATA_DIR / "temp"
SETTINGS_FILE = DATA_DIR / "settings.json"


# ── 图标：根据平台自动选择 ────────────────────────────────
import platform as _platform
if _platform.system() == "Darwin":
    ICON_FILE = BASE_DIR / "icon.icns"
elif _platform.system() == "Windows":
    ICON_FILE = BASE_DIR / "icon.ico"
else:
    ICON_FILE = BASE_DIR / "icon.png"


# ═══════════════════════════════════════════════════════════════
# Lifespan
# ═══════════════════════════════════════════════════════════════

@asynccontextmanager
async def lifespan(app: FastAPI):
    tm = get_task_manager()
    tm.start()
    # Auto-download missing dependencies in background
    ensure_dependencies_async()
    logger.info("AMDL server started")
    yield
    await tm.stop()
    logger.info("AMDL server stopped")


# ═══════════════════════════════════════════════════════════════
# FastAPI app
# ═══════════════════════════════════════════════════════════════

app = FastAPI(
    title="AMDL API",
    description="Apple Music Downloader API",
    version=__version__,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# Allow overriding CORS origins via environment variable for production deployments.
# Defaults to ["*"] for local/desktop use; set AMDL_CORS_ORIGINS for stricter control.
_CORS_ORIGINS = os.environ.get("AMDL_CORS_ORIGINS", "*").split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


_LOCAL_WRAPPER_HOSTS = {"localhost", "127.0.0.1", "::1"}
_LEGACY_WRAPPER_URL = "http://127.0.0.1"
_DEFAULT_WRAPPER_URL = "http://127.0.0.1:8080"
_WRAPPER_CHALLENGE_PATH = "/session/challenge"
_WRAPPER_SESSION_STATES = ("authenticated", "logged_out", "expired")
_ALAC_CODECS = (SongCodec.ALAC, SongCodec.ALAC_LOSSLESS, SongCodec.ALAC_HIRES)
_SECRET_SETTING_KEYS = {"apple_id", "username", "password", "code", "two_factor_code"}


def _migrate_wrapper_url(value: str) -> str:
    return _DEFAULT_WRAPPER_URL if value.strip().rstrip("/") == _LEGACY_WRAPPER_URL else value


def _local_wrapper_url(value: str) -> str:
    raw = value.strip()
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid wrapper URL") from exc
    if (
        parsed.scheme != "http"
        or parsed.hostname not in _LOCAL_WRAPPER_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise ValueError("Wrapper URL must be a local HTTP URL without a path")
    return _migrate_wrapper_url(raw.rstrip("/"))


async def _wrapper_request(
    method: str,
    wrapper_url: str,
    path: str,
    *,
    payload: dict | None = None,
) -> httpx.Response:
    try:
        # Loopback Wrapper requests must not inherit external proxies or CA settings.
        # Wrapper gives each interactive authentication step up to 610 seconds.
        timeout = 620.0 if method == "POST" and path in ("/session/login", _WRAPPER_CHALLENGE_PATH) else 30.0
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=5.0), trust_env=False,
        ) as client:
            return await client.request(method, f"{wrapper_url}{path}", json=payload)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Wrapper is not reachable") from exc


def _wrapper_json(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _wrapper_error_code(body: dict) -> str | None:
    error = body.get("error")
    if isinstance(error, dict) and isinstance(error.get("code"), str):
        return error["code"]
    return None


def _wrapper_challenge_id(response: httpx.Response, body: dict) -> str | None:
    challenge_id = body.get("challenge_id")
    if (
        response.status_code == 202
        and body.get("status") == "challenge"
        and body.get("kind") == "two_factor"
        and isinstance(challenge_id, str)
        and 0 < len(challenge_id) <= 64
    ):
        return challenge_id
    return None


def _wrapper_status(version: str, *, compatible: bool, auth_state: str = "unknown") -> dict:
    authenticated = auth_state == "authenticated"
    return {
        "reachable": True,
        "version": version if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) else None,
        "compatible": compatible,
        "authenticated": authenticated,
        "auth_state": auth_state,
        # V2 readiness comes from a compatible profile and authenticated session.
        "playback_ready": compatible and authenticated,
    }


def _wrapper_auth_error(response: httpx.Response, body: dict, message: str) -> HTTPException:
    """Translate the public Wrapper error codes used by the auth UI."""
    detail = {"message": message}
    status = 503 if response.status_code == 503 else 502
    code = _wrapper_error_code(body)
    if code == "authentication_failed":
        status = 401
        detail.update(reason="authentication_failed", auth_state="failed")
    elif code == "worker_busy":
        detail["reason"] = "worker_busy"
    elif code in ("no_pending_challenge", "invalid_challenge", "challenge_expired"):
        status = 409
        detail["reason"] = "challenge_expired"
    return HTTPException(status_code=status, detail=detail)


# ═══════════════════════════════════════════════════════════════
# Models
# ═══════════════════════════════════════════════════════════════

class DownloadRequest(BaseModel):
    urls: list[str] = Field(..., min_length=1)
    cookies_path: str | None = Field(default=None)
    use_wrapper: bool = Field(default=False)
    wrapper_url: str = Field(default=_DEFAULT_WRAPPER_URL)
    output_path: str = Field(default="./Apple Music")
    output_layout: OutputLayout = "artist_album"
    existing_library_path: str | None = Field(default=None)
    temp_path: str = Field(default="./temp")
    wvd_path: str | None = Field(default=None)
    ffmpeg_path: str = Field(default="ffmpeg")
    download_mode: DownloadMode = Field(default=DownloadMode.NATIVE)
    codec_song: SongCodec = Field(default=SongCodec.AAC_WEB)
    codec_music_video: MusicVideoCodec = Field(default=MusicVideoCodec.H264)
    quality_post: UploadedVideoQuality = Field(
        default=UploadedVideoQuality.BEST,
        validation_alias=AliasChoices("quality_post", "quality_uploaded_video"),
    )
    synced_lyrics_format: SyncedLyricsFormat = Field(default=SyncedLyricsFormat.LRC)
    cover_format: CoverFormat = Field(default=CoverFormat.JPG)
    cover_size: int = Field(default=1200, ge=50, le=5000)
    truncate: int | None = None
    audio_format: str | None = Field(default=None)
    video_format: str | None = Field(default=None)
    template_folder_album: str = Field(default="{album_artist}/{album}")
    template_folder_compilation: str = Field(default="Compilations/{album}")
    template_file_single_disc: str = Field(default="{track:02d} {title}")
    template_file_multi_disc: str = Field(default="{disc}-{track:02d} {title}")
    template_folder_no_album: str = Field(default="{artist}/Unknown Album")
    template_file_no_album: str = Field(default="{title}")
    template_file_playlist: str = Field(default="Playlists/{playlist_artist}/{playlist_title}")
    template_date: str = Field(default="%Y-%m-%dT%H:%M:%SZ")
    exclude_tags: str | None = Field(default=None)
    overwrite: bool = Field(default=False)
    save_cover: bool = Field(default=False)
    save_playlist: bool = Field(default=False)
    synced_lyrics_only: bool = Field(default=False)
    no_synced_lyrics: bool = Field(default=False)
    disable_music_video_skip: bool = Field(default=False)
    read_urls_as_txt: bool = Field(default=False)
    language: str = Field(default="en-US")
    log_level: str = Field(default="INFO")

    @field_validator("wrapper_url")
    @classmethod
    def _validate_wrapper_url(cls, v: str) -> str:
        return _local_wrapper_url(v)

    @field_validator(
        "codec_song", "codec_music_video", "download_mode", "quality_post",
        "synced_lyrics_format", "cover_format", mode="before",
    )
    @classmethod
    def _coerce_enum(cls, value, info: ValidationInfo):
        if not isinstance(value, str):
            return value
        normalized = value.strip().lower().replace("_", "-")
        if info.field_name == "cover_format" and normalized == "raw":
            return CoverFormat.JPG
        for member in cls.model_fields[info.field_name].annotation:
            if normalized in (member.value.lower().replace("_", "-"), member.name.lower().replace("_", "-")):
                return member
        return value

    @field_validator("download_mode")
    @classmethod
    def _use_native_download_mode(cls, value: DownloadMode) -> DownloadMode:
        return DownloadMode.NATIVE

    @model_validator(mode="after")
    def _validate_auth_mode(self):
        if self.use_wrapper:
            if self.codec_song in _ALAC_CODECS:
                self.audio_format = None
            return self
        if self.codec_song in _ALAC_CODECS:
            raise ValueError("ALAC requires wrapper mode")
        if not self.cookies_path or not self.cookies_path.strip():
            raise ValueError("cookies_path must not be empty in cookies mode")
        self.cookies_path = self.cookies_path.strip()
        path = Path(self.cookies_path).expanduser()
        if not path.is_absolute() and not path.exists():
            path = DATA_DIR / path
        if not path.exists():
            raise ValueError(f"Cookies file not found: {self.cookies_path}")
        if not path.is_file():
            raise ValueError(f"Not a file: {self.cookies_path}")
        self.cookies_path = str(path.resolve())
        return self

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, v: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if v.upper() not in allowed:
            raise ValueError(f"Invalid log level: {v}, options: {', '.join(sorted(allowed))}")
        return v.upper()

    @field_validator("wvd_path", "exclude_tags")
    @classmethod
    def _normalize_optional_text(cls, value: str | None) -> str | None:
        return (value or "").strip() or None

    @field_validator("truncate")
    @classmethod
    def _normalize_truncate(cls, value: int | None) -> int | None:
        return value if value is not None and value > 0 else None

    @field_validator("audio_format", "video_format")
    @classmethod
    def _validate_conversion_format(cls, value: str | None, info: ValidationInfo) -> str | None:
        normalized = (value or "").strip().lower()
        presets = _AUDIO_PRESETS if info.field_name == "audio_format" else _VIDEO_PRESETS
        if normalized and normalized not in presets:
            raise ValueError(f"Unsupported format: {value}")
        return normalized or None

    @field_validator(
        "template_folder_album", "template_folder_compilation", "template_file_single_disc",
        "template_file_multi_disc", "template_folder_no_album", "template_file_no_album",
        "template_file_playlist", "template_date",
    )
    @classmethod
    def _normalize_template(cls, value: str, info: ValidationInfo) -> str:
        return value if value.strip() else cls.model_fields[info.field_name].default


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str = __version__


class DependencyCheckItem(BaseModel):
    name: str
    found: bool
    path: str | None = None
    version: str | None = None


class DependencyCheckResponse(BaseModel):
    all_ok: bool
    dependencies: list[DependencyCheckItem]


class WrapperConnection(BaseModel):
    wrapper_url: str = Field(default=_DEFAULT_WRAPPER_URL)

    @field_validator("wrapper_url")
    @classmethod
    def _validate_wrapper_url(cls, v: str) -> str:
        return _local_wrapper_url(v)


class WrapperLoginRequest(WrapperConnection):
    apple_id: str = Field(min_length=1)
    password: SecretStr = Field(min_length=1)

    @field_validator("apple_id")
    @classmethod
    def _validate_apple_id(cls, v: str) -> str:
        value = v.strip()
        if not value:
            raise ValueError("Apple ID must not be empty")
        return value


class WrapperTwoFactorRequest(WrapperConnection):
    code: SecretStr

    @model_validator(mode="after")
    def _validate_code(self):
        code = self.code.get_secret_value().strip()
        if re.fullmatch(r"[0-9]{6}", code) is None:
            raise ValueError("2FA code must contain exactly 6 digits")
        self.code = SecretStr(code)
        return self


@app.exception_handler(RequestValidationError)
async def _handle_request_validation_error(request: Request, error: RequestValidationError):
    if request.scope.get("endpoint") in (wrapper_login, wrapper_login_2fa):
        detail = [{key: item[key] for key in ("type", "loc", "msg")} for item in error.errors()]
        return JSONResponse(status_code=422, content={"detail": detail})
    return await request_validation_exception_handler(request, error)


class WrapperSetupRequest(BaseModel):
    apkm_path: str | None = None
    replace_existing: bool = False

    @field_validator("apkm_path")
    @classmethod
    def _validate_apkm_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        path = Path(value).expanduser()
        if not path.is_absolute() or path.suffix.lower() not in (".apk", ".apkm"):
            raise ValueError("APKM path must be an absolute .apk or .apkm path")
        return str(path)


class TaskSubmitResponse(BaseModel):
    task_id: str
    status: str
    message: str


class TaskInfoResponse(BaseModel):
    id: str
    status: str
    phase: str = "pending"
    progress: dict
    parsing: dict | None = None
    error_count: int
    message: str
    logs: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str
    urls: list[str]


class TaskListResponse(BaseModel):
    tasks: list[TaskInfoResponse]
    total: int


class ApiInfoResponse(BaseModel):
    api_version: str
    supported_codecs_song: list[dict[str, str]]
    supported_codecs_music_video: list[dict[str, str]]
    supported_cover_formats: list[dict[str, str]]
    supported_download_modes: list[dict[str, str]]
    supported_audio_conversion_formats: list[str]
    supported_video_conversion_formats: list[str]


# ═══════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════

def _find_executable(name: str, custom_path: str | None = None) -> DependencyCheckItem:
    """Find the executable and read its version."""
    found_path = find_binary(name, custom_path)
    if found_path and Path(found_path).exists():
        resolved = Path(found_path).resolve()
        try:
            result = subprocess.run(
                [str(resolved), "-version"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=_SUBPROCESS_FLAGS,
            )
            version_line = (result.stdout or result.stderr).partition("\n")[0].strip() or None
        except Exception:
            version_line = None
        return DependencyCheckItem(
            name=name,
            found=True,
            path=str(resolved),
            version=version_line,
        )

    return DependencyCheckItem(name=name, found=False)


# ═══════════════════════════════════════════════════════════════
# API — System
# ═══════════════════════════════════════════════════════════════

@app.get("/api/health", response_model=HealthResponse, tags=["system"])
async def health_check():
    return HealthResponse()


def _migrate_settings(settings: dict) -> None:
    wrapper_url = settings.get("wrapper_url")
    if isinstance(wrapper_url, str):
        settings["wrapper_url"] = _migrate_wrapper_url(wrapper_url)
    settings.pop("wrapper_decrypt_host", None)
    settings.pop("wrapper_decrypt_port", None)
    settings.pop("mp4box_path", None)
    settings.pop("nm3u8dlre_path", None)
    if settings.get("cover_format") == "raw":
        settings["cover_format"] = CoverFormat.JPG.value
    if settings.get("download_mode") in (DownloadMode.YTDLP, DownloadMode.NM3U8DLRE):
        settings["download_mode"] = DownloadMode.NATIVE.value
    if settings.get("audio_format") == "alac" or settings.get("codec_song") in _ALAC_CODECS:
        settings["audio_format"] = ""


@app.get("/api/settings", tags=["system"])
async def get_settings():
    if SETTINGS_FILE.exists():
        try:
            settings = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            _migrate_settings(settings)
            return JSONResponse(content=settings)
        except Exception:
            pass
    return JSONResponse(content={})


@app.post("/api/settings", tags=["system"])
async def save_settings(payload: dict):
    secret_keys = {
        key for key in payload
        if key.lower() in _SECRET_SETTING_KEYS
        or key.lower().endswith(("_password", "_2fa", "_2fa_code", "_apple_id", "_username"))
    }
    if secret_keys:
        raise HTTPException(status_code=422, detail="Credentials must not be stored in settings")
    existing: dict = {}
    if SETTINGS_FILE.exists():
        try:
            saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                existing = saved
        except (OSError, ValueError):
            pass
    existing.update(payload)
    _migrate_settings(existing)
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    pending = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=SETTINGS_FILE.parent, delete=False)
    pending_path = Path(pending.name)
    try:
        with pending:
            json.dump(existing, pending, ensure_ascii=False, indent=2)
        pending_path.replace(SETTINGS_FILE)
    finally:
        pending_path.unlink(missing_ok=True)
    return JSONResponse(content={"status": "ok"})



@app.get("/api/info", response_model=ApiInfoResponse, tags=["system"])
async def get_api_info():
    return ApiInfoResponse(
        api_version=__version__,
        supported_codecs_song=[{"value": c.value, "label": c.name} for c in SongCodec],
        supported_codecs_music_video=[{"value": c.value, "label": c.name} for c in MusicVideoCodec],
        supported_cover_formats=[{"value": c.value, "label": c.name} for c in CoverFormat],
        supported_download_modes=[{"value": DownloadMode.NATIVE.value, "label": DownloadMode.NATIVE.name}],
        supported_audio_conversion_formats=list(_AUDIO_PRESETS),
        supported_video_conversion_formats=list(_VIDEO_PRESETS),
    )


# ── Update Checker ──────────────────────────────────────────
_RELEASE_REPO = "Casper-Feehily/AppleMusic-Downloader-enhanced"
_RELEASES_URL = f"https://github.com/{_RELEASE_REPO}/releases"
_UPDATE_CACHE: dict = {"time": 0.0, "data": None}


def _parse_version(version: str) -> tuple[int, ...]:
    if not re.fullmatch(r"v?\d+\.\d+\.\d+", version):
        raise ValueError("Release tag must be a three-part version")
    return tuple(map(int, version.lstrip("v").split(".")))


@app.get("/api/system/check-update", tags=["system"])
async def check_update(force: bool = False):
    now = time.monotonic()
    cached = _UPDATE_CACHE["data"]
    if not force and cached is not None and now - _UPDATE_CACHE["time"] < 600:
        return JSONResponse(content=cached)

    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
            response = await client.get(
                f"https://api.github.com/repos/{_RELEASE_REPO}/releases/latest",
                headers={
                    "User-Agent": f"AppleMusicDownloader/{__version__}",
                    "Accept": "application/vnd.github+json",
                },
            )
            response.raise_for_status()
            release = response.json()
            if not isinstance(release, dict) or not isinstance(release.get("tag_name"), str):
                raise ValueError("GitHub response is missing the release tag")
            latest = release["tag_name"].lstrip("v")
            result = {
                "has_update": _parse_version(release["tag_name"]) > _parse_version(__version__),
                "current_version": __version__,
                "latest_version": latest,
                "release_notes": release.get("body") or "",
                "release_url": release.get("html_url") or _RELEASES_URL,
            }
    except (httpx.HTTPError, ValueError) as exc:
        logger.debug("Failed to check for updates: %s", exc)
        if force:
            raise HTTPException(status_code=502, detail="Could not check for updates") from exc
        result = cached or {
            "has_update": False,
            "current_version": __version__,
            "latest_version": __version__,
            "release_notes": "",
            "release_url": _RELEASES_URL,
        }

    else:
        _UPDATE_CACHE.update(time=now, data=result)
    return JSONResponse(content=result)


@app.get("/api/dependencies", response_model=DependencyCheckResponse, tags=["system"])
async def check_dependencies(ffmpeg_path: str = ""):
    ffmpeg = _find_executable("ffmpeg", ffmpeg_path or None)
    return DependencyCheckResponse(all_ok=ffmpeg.found, dependencies=[ffmpeg])


@app.get("/api/dependencies/download-progress", tags=["system"])
async def dep_download_progress():
    """Get the progress of auto-downloading missing dependencies."""
    if find_binary("ffmpeg"):
        return {"dependencies": {"ffmpeg": {"status": "ok", "progress": 100, "error": ""}}}
    progress = get_progress()
    return {"dependencies": {"ffmpeg": progress["ffmpeg"]} if "ffmpeg" in progress else {}}


# ═══════════════════════════════════════════════════════════════
# API — Wrapper v2
# ═══════════════════════════════════════════════════════════════

@app.get("/api/wrapper/status", tags=["wrapper"])
async def wrapper_status(
    wrapper_url: str = Query(default=_DEFAULT_WRAPPER_URL),
):
    try:
        wrapper_url = _local_wrapper_url(wrapper_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    response = await _wrapper_request("GET", wrapper_url, "/info")
    if not response.is_success:
        raise HTTPException(
            status_code=502,
            detail=f"Wrapper /info returned HTTP {response.status_code}. "
            "Check the configured HTTP port and /health at the same address.",
        )
    info = _wrapper_json(response)
    version = info.get("version")
    if not isinstance(version, str):
        raise HTTPException(
            status_code=502,
            detail="Invalid Wrapper /info response. Check the configured HTTP port "
            "and /health at the same address.",
        )
    try:
        WrapperApi.validate_info(info)
    except GamdlApiResponseError:
        return _wrapper_status(version, compatible=False)

    response = await _wrapper_request("GET", wrapper_url, "/session")
    session = _wrapper_json(response)
    if response.status_code == 503:
        if _wrapper_error_code(session) == "worker_busy":
            challenge = await _wrapper_request("GET", wrapper_url, _WRAPPER_CHALLENGE_PATH)
            if _wrapper_challenge_id(challenge, _wrapper_json(challenge)):
                return _wrapper_status(version, compatible=True, auth_state="awaiting_2fa")
            raise HTTPException(status_code=503, detail="Wrapper's Apple Music worker is busy. Try again shortly.")
        raise HTTPException(
            status_code=503,
            detail="Wrapper HTTP is running, but its Apple Music worker is unavailable. "
            "Check the Wrapper container logs.",
        )
    state = session.get("state")
    if response.status_code != 200 or state not in _WRAPPER_SESSION_STATES:
        raise HTTPException(status_code=502, detail="Invalid Wrapper /session response.")
    return _wrapper_status(version, compatible=True, auth_state=state)


@app.get("/api/wrapper/setup/status", tags=["wrapper"])
async def wrapper_setup_status():
    from amdl.wrapper_setup import get_wrapper_setup_manager

    return await asyncio.to_thread(get_wrapper_setup_manager().status)


@app.post("/api/wrapper/setup", status_code=202, tags=["wrapper"])
async def wrapper_setup(request: WrapperSetupRequest):
    from amdl.wrapper_setup import SetupBusy, get_wrapper_setup_manager

    try:
        return get_wrapper_setup_manager().start(request.apkm_path, request.replace_existing)
    except SetupBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/wrapper/login", tags=["wrapper"])
async def wrapper_login(request: WrapperLoginRequest):
    response = await _wrapper_request(
        "POST",
        request.wrapper_url,
        "/session/login",
        payload={
            "username": request.apple_id.strip(),
            "password": request.password.get_secret_value(),
        },
    )
    return _wrapper_login_result(response, "Wrapper login failed")


def _wrapper_login_result(response: httpx.Response, error_message: str):
    body = _wrapper_json(response)
    if response.status_code == 200 and body.get("state") == "authenticated":
        return {"state": "authenticated"}
    if _wrapper_challenge_id(response, body):
        return JSONResponse(status_code=202, content={"state": "requires_2fa"})
    raise _wrapper_auth_error(response, body, error_message)


@app.post("/api/wrapper/login/2fa", tags=["wrapper"])
async def wrapper_login_2fa(request: WrapperTwoFactorRequest):
    challenge = await _wrapper_request("GET", request.wrapper_url, _WRAPPER_CHALLENGE_PATH)
    body = _wrapper_json(challenge)
    challenge_id = _wrapper_challenge_id(challenge, body)
    if challenge_id is None:
        raise _wrapper_auth_error(challenge, body, "Wrapper 2FA login failed")
    response = await _wrapper_request(
        "POST",
        request.wrapper_url,
        _WRAPPER_CHALLENGE_PATH,
        payload={"challenge_id": challenge_id, "code": request.code.get_secret_value()},
    )
    return _wrapper_login_result(response, "Wrapper 2FA login failed")


@app.delete("/api/wrapper/login", tags=["wrapper"])
async def wrapper_logout(
    wrapper_url: str = Query(default=_DEFAULT_WRAPPER_URL),
):
    try:
        wrapper_url = _local_wrapper_url(wrapper_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    response = await _wrapper_request("POST", wrapper_url, "/session/close")
    body = _wrapper_json(response)
    if response.status_code != 200 or body.get("state") != "closed":
        raise _wrapper_auth_error(response, body, "Wrapper logout failed")
    return {"state": "logged_out"}


@app.delete("/api/temp", tags=["system"])
async def clean_temp():
    count = 0
    if TEMP_DIR.exists():
        for item in TEMP_DIR.iterdir():
            try:
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item)
                else:
                    item.unlink()
                count += 1
            except OSError as exc:
                logger.warning("Failed to clean a temporary item: %s", exc)
    return {"message": f"Cleaned {count} items from temp directory"}


# ═══════════════════════════════════════════════════════════════
# API — Tasks
# ═══════════════════════════════════════════════════════════════

@app.post("/api/tasks", response_model=TaskSubmitResponse, tags=["tasks"])
async def submit_task(request: DownloadRequest):
    tm = get_task_manager()
    try:
        task_id = await tm.submit(request.model_dump())
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return TaskSubmitResponse(task_id=task_id, status="pending", message="Task submitted")


@app.get("/api/tasks", response_model=TaskListResponse, tags=["tasks"])
async def list_tasks():
    tm = get_task_manager()
    tasks = tm.list_tasks()
    return TaskListResponse(
        tasks=[TaskInfoResponse(**t.to_dict()) for t in tasks],
        total=len(tasks),
    )


@app.get("/api/tasks/{task_id}", response_model=TaskInfoResponse, tags=["tasks"])
async def get_task(task_id: str):
    tm = get_task_manager()
    task = tm.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    return TaskInfoResponse(**task.to_dict())


@app.delete("/api/tasks/{task_id}", tags=["tasks"])
async def cancel_task(task_id: str, delete: bool = False):
    tm = get_task_manager()
    task = tm.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    if delete or task.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
        await tm.delete_task(task_id)
        return {"message": "Task removed", "task_id": task_id}
    await tm.cancel_task(task_id)
    return {"message": "Task cancelled", "task_id": task_id}


@app.delete("/api/tasks", tags=["tasks"])
async def clear_finished_tasks():
    count = await get_task_manager().clear_finished()
    return {"message": f"Cleared {count} finished tasks", "cleared_count": count}


# ═══════════════════════════════════════════════════════════════
# WebSocket
# ═══════════════════════════════════════════════════════════════

@app.websocket("/api/ws/{task_id}")
async def task_progress_ws(websocket: WebSocket, task_id: str):
    tm = get_task_manager()
    await websocket.accept()

    ok = await tm.subscribe(task_id, websocket)
    if not ok:
        await websocket.send_json({"type": "error", "message": f"Task not found: {task_id}"})
        await websocket.close(code=1008)
        return

    try:
        while True:
            data = await websocket.receive_text()
            try:
                message = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(message, dict) and message.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        await tm.unsubscribe(task_id, websocket)


# ═══════════════════════════════════════════════════════════════
# Static files (Next.js build output for pywebview)
# ═══════════════════════════════════════════════════════════════

@app.get("/", response_class=HTMLResponse)
async def serve_index():
    index = FRONTEND_OUT / "index.html"
    if index.exists():
        return FileResponse(index)
    return HTMLResponse(
        content="<html><body>Frontend not built. Run: cd src/frontend && npm run build</body></html>",
        status_code=200,
    )


@app.get("/{full_path:path}", response_class=FileResponse)
async def serve_static(full_path: str):
    # API routes that were not matched above must return 404 JSON, never index.html
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse({"detail": f"API endpoint not found: /{full_path}"}, status_code=404)

    file_path = (FRONTEND_OUT / full_path).resolve()
    root = FRONTEND_OUT.resolve()
    if file_path.is_relative_to(root) and file_path.exists() and file_path.is_file():
        return FileResponse(file_path)
    index = FRONTEND_OUT / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse({"error": "Not found"}, status_code=404)


# ═══════════════════════════════════════════════════════════════
# pywebview desktop API
# ═══════════════════════════════════════════════════════════════

class PywebviewApi:
    def __init__(self, window_ref: list):
        from amdl.updater import UpdateManager

        self._window_ref = window_ref
        self._updater = UpdateManager(DATA_DIR, get_task_manager(), lambda: self._window_ref[0].destroy())

    def update_status(self) -> dict:
        return self._updater.status()

    def start_update(self) -> dict:
        from amdl.updater import UpdateError

        try:
            return self._updater.start()
        except UpdateError as exc:
            return {**self._updater.status(), "phase": "error", "error": str(exc)}

    def open_file(self, **kwargs) -> str | None:
        import webview
        from webview import FileDialog

        result = self._window_ref[0].create_file_dialog(
            FileDialog.OPEN,
            file_types=("Text files (*.txt)", "All files (*.*)"),
        )
        return result[0] if result else None

    def open_folder(self, **kwargs) -> str | None:
        import webview
        from webview import FileDialog

        result = self._window_ref[0].create_file_dialog(
            FileDialog.FOLDER,
        )
        return result[0] if result else None

    def open_apkm(self, **kwargs) -> str | None:
        from webview import FileDialog

        result = self._window_ref[0].create_file_dialog(
            FileDialog.OPEN,
            file_types=("Apple Music package (*.apkm;*.apk)", "All files (*.*)"),
        )
        return result[0] if result else None

    def save_file(self, **kwargs) -> str | None:
        import webview
        from webview import FileDialog

        result = self._window_ref[0].create_file_dialog(
            FileDialog.SAVE,
            file_types=("All files (*.*)",),
        )
        return result[0] if result else None


# ═══════════════════════════════════════════════════════════════
# Entry points
# ═══════════════════════════════════════════════════════════════

# ── single-instance lock ────────────────────────────────────
# Prevent multiple `run_desktop()` calls from spawning duplicate
# uvicorn processes and windows.
# Uses BOTH a threading lock (thread-safe) and a TCP port bind (process-safe).
_LOCK_PORT = 51_999
_LOCK_SOCKET: list[socket.socket | None] = [None]
_LOCK_THREAD = threading.Lock()


def _acquire_instance_lock() -> bool:
    with _LOCK_THREAD:
        if _LOCK_SOCKET[0] is not None:
            return False
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", _LOCK_PORT))
            s.listen(1)
            _LOCK_SOCKET[0] = s
            return True
        except OSError:
            return False


def _release_instance_lock() -> None:
    with _LOCK_THREAD:
        if _LOCK_SOCKET[0] is not None:
            try:
                _LOCK_SOCKET[0].close()
            except Exception:
                pass
            _LOCK_SOCKET[0] = None


def _is_port_available(port: int, host: str = "127.0.0.1") -> bool:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as server_socket:
        try:
            server_socket.bind((host, port))
        except OSError:
            return False
    return True


def _find_free_port(start: int = 8000, max_attempts: int = 50, host: str = "127.0.0.1") -> int:
    """Find the first available port on the requested bind address."""
    for port in range(start, min(start + max_attempts, 65536)):
        if _is_port_available(port, host):
            return port
    return start


def run_server(host: str = "127.0.0.1", port: int | None = None, log_level: str = "info"):
    import uvicorn

    if port is None:
        configured_port = os.environ.get("PORT", "")
        if re.fullmatch(r"[0-9]{1,5}", configured_port) and 1 <= int(configured_port) <= 65535:
            port = int(configured_port)
        else:
            port = _find_free_port(host=host)
            if port != 8000:
                logger.info("Port 8000 in use — using port %d instead", port)

    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    uvicorn.run(app, host=host, port=int(port), log_level=log_level)


def run_desktop(host: str = "127.0.0.1", port: int | None = None):
    # Single-instance guard: only one desktop window allowed.
    # Acquires the lock BEFORE starting the server thread, so that
    # any concurrent call to run_desktop() (e.g. from a forked process
    # or re-import) will bail immediately.
    if not _acquire_instance_lock():
        logger.warning("Another AMDL desktop instance is already running — skipping")
        return

    import webview

    if port is None:
        port = _find_free_port(host=host)
    if not _is_port_available(port, host):
        logger.error("Desktop API port %d is unavailable on %s", port, host)
        _release_instance_lock()
        return

    server_thread = threading.Thread(target=run_server, args=(host, port), daemon=True)
    server_thread.start()

    connect_host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    url_host = f"[{connect_host}]" if ":" in connect_host else connect_host
    url = f"http://{url_host}:{port}"
    for _ in range(40):
        try:
            with socket.create_connection((connect_host, port), timeout=0.1):
                break
        except OSError:
            if not server_thread.is_alive():
                _release_instance_lock()
                return
            time.sleep(0.1)
    window_ref: list = []
    api = PywebviewApi(window_ref)

    kwargs: dict = dict(
        title="Apple Music Downloader",
        url=url,
        width=1200,
        height=800,
        min_size=(800, 600),
        resizable=True,
        js_api=api,
    )

    # 设置窗口图标（pywebview >= 6.0 才支持 icon 参数）
    if ICON_FILE.exists():
        try:
            _v = tuple(int(x) for x in getattr(webview, "__version__", "0").split(".")[:2])
        except Exception:
            _v = (0, 0)
        if _v >= (6, 0):
            kwargs["icon"] = str(ICON_FILE)

    window = webview.create_window(**kwargs)
    window_ref.append(window)
    webview.start(debug=False)


if __name__ == "__main__":
    import sys

    if "--desktop" in sys.argv:
        run_desktop()
    else:
        run_server()
