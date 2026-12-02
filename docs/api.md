# AMDL API Guide

Base URL: `http://127.0.0.1:8000`

---

## System

### GET /api/health

Health check.

**Response:**
```json
{
  "status": "ok",
  "version": "2.0.0"
}
```

---

### GET /api/info

Get supported options for dynamic rendering.

**Response:**
```json
{
  "api_version": "2.0.0",
  "supported_codecs_song": [
    {"value": "aac-web", "label": "AAC_WEB"},
    {"value": "alac", "label": "ALAC"}
  ],
  "supported_codecs_music_video": [...],
  "supported_cover_formats": [...],
  "supported_download_modes": [...],
  "supported_audio_conversion_formats": ["mp3","flac","wav","aac","m4a","ogg"],
  "supported_video_conversion_formats": ["mp4","mov","mkv","avi","webm"]
}
```

---

### GET /api/system/check-update

Compare the installed version with the latest GitHub Release of the enhanced edition. Pass `force=true` to bypass the cached result. A failed forced check returns HTTP 502.

**Response:**
```json
{
  "current_version": "2.4.15",
  "latest_version": "2.4.15",
  "has_update": false,
  "release_notes": "",
  "release_url": "https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced/releases"
}
```

---

### GET /api/dependencies

Check FFmpeg availability.

**Query params:**

| Param | Type | Default | Description |
|---|---|---|---|
| `ffmpeg_path` | string | `""` | Custom ffmpeg path |

**Response:**
```json
{
  "all_ok": true,
  "dependencies": [
    {
      "name": "ffmpeg",
      "found": true,
      "path": "/opt/homebrew/bin/ffmpeg",
      "version": "ffmpeg version 7.0 ..."
    }
  ]
}
```

---

### DELETE /api/temp

Clean the temp directory.

**Response:**
```json
{"message": "Cleaned 15 items from temp directory"}
```

---

## Tasks

### POST /api/tasks

Submit a download task.

**Request body:**

```json
{
  "urls": ["https://music.apple.com/us/album/xxx"],
  "cookies_path": "/path/to/cookies.txt",
  "use_wrapper": false,
  "wrapper_url": "http://127.0.0.1:8080",

  "output_path": "./Apple Music",
  "output_layout": "artist_album",
  "existing_library_path": null,
  "temp_path": "./temp",
  "ffmpeg_path": "ffmpeg",

  "codec_song": "aac-web",
  "codec_music_video": "h264",
  "quality_post": "best",
  "synced_lyrics_format": "lrc",
  "cover_format": "jpg",
  "cover_size": 1200,

  "audio_format": null,
  "video_format": null,

  "overwrite": false,
  "save_cover": false,
  "save_playlist": false,
  "no_synced_lyrics": false,
  "synced_lyrics_only": false,
  "language": "en-US"
}
```

**Required fields:** `urls`. `cookies_path` is required only when `use_wrapper=false` (the API-compatible default). ALAC requires `use_wrapper=true`. The Wrapper HTTP address must use local loopback. Use a compatible stable Wrapper v2 1.x build.

**Optional fields with defaults shown above.** Omit or pass `null` for defaults.

Set `no_synced_lyrics` to skip fetching lyrics, including plain lyrics embedded in audio. Set `synced_lyrics_only` to save synchronized lyrics without downloading audio or video.

`output_layout` accepts `artist_album` (the existing directory and filename templates), `artist` (one folder per track artist), or `flat` (directly under `output_path`). The latter two use the track title for the filename and append `（1）`, `（2）`, and so on for duplicate names in the same folder. Lyrics and covers share the track's basename.

Set `existing_library_path` to an existing directory on the server to skip songs found there or in its subdirectories. The task matches Apple Music song IDs or embedded title, artist, and album tags. Missing songs still go to `output_path`.

**Enum values:**

| Field | Options |
|---|---|
| `codec_song` | See `/api/info` |
| `codec_music_video` | See `/api/info` |
| `cover_format` | `jpg`, `png`, `raw` |
| `audio_format` | `mp3`, `flac`, `wav`, `aac`, `m4a`, `ogg`, or `null` |
| `video_format` | `mp4`, `mov`, `mkv`, `avi`, `webm`, or `null` |

**Response:**
```json
{
  "task_id": "task-abc123",
  "status": "pending",
  "message": "Task submitted"
}
```

---

## Wrapper v2 authentication

These endpoints proxy only a local wrapper and never return developer or music-user tokens:

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/wrapper/status?wrapper_url=http://127.0.0.1:8080` | Reachability, API compatibility, login state, and playback readiness |
| `POST` | `/api/wrapper/login` | One-time Apple ID/password login; `202` means 2FA is required |
| `POST` | `/api/wrapper/login/2fa` | Submit the six-digit 2FA code |
| `DELETE` | `/api/wrapper/login?wrapper_url=http://127.0.0.1:8080` | Log out or switch accounts |

Credentials must not be sent to `/api/settings`; that endpoint rejects credential-like keys.

---

### GET /api/tasks

List all tasks (newest first).

**Response:**
```json
{
  "tasks": [
    {
      "id": "task-abc123",
      "status": "running",
      "progress": {"completed": 3, "total": 10, "percent": 30.0},
      "error_count": 0,
      "message": "Downloading track 4 of 10 ...",
      "created_at": "2026-07-05T12:00:00Z",
      "updated_at": "2026-07-05T12:01:15Z",
      "urls": ["https://music.apple.com/us/album/xxx"]
    }
  ],
  "total": 1
}
```

**Task status values:** `pending`, `running`, `completed`, `failed`, `cancelled`

Tasks also include `phase` (`pending`, `parsing`, or `downloading`) and a
separate `parsing` object, for example
`{"completed": 98, "total": 335, "current_title": "I Still..."}`.
`parsing.total` is `null` until the collection size is known. Parse counts reset
for each input URL or child album and include tracks that could not be resolved. The existing
`progress` object counts downloaded files only. The `parsing` field is `null` outside active metadata resolution. Terminal task `status` takes
precedence over the last active phase.

---

### GET /api/tasks/{task_id}

Get details of a specific task.

**Response:** Same as single task object in list response above.

**Error (404):**
```json
{"detail": "Task not found: task-xxx"}
```

---

### DELETE /api/tasks/{task_id}

Cancel a pending or running task, or remove a finished task from history. Pass `?delete=true` to cancel and remove a task in one request. Downloaded files are retained.

**Response:**
```json
{"message": "Task cancelled", "task_id": "task-abc123"}
```

**Error (404):**
```json
{"detail": "Task not found: task-xxx"}
```

### DELETE /api/tasks

Remove finished tasks from history. The response includes `cleared_count`.

---

## WebSocket

### WS /api/ws/{task_id}

Real-time download progress stream.

Connect after submitting a task via `POST /api/tasks`.

**Messages received from server:**

```json
// Initial state on connect
{"type": "subscribed", "task_id": "task-abc123", "status": "pending", "progress": {...}}

// Progress update
{"type": "progress", "completed": 5, "total": 10, "percent": 50.0}

// Metadata parsing (separate from file download progress)
{"type": "parsing", "phase": "parsing", "parsing": {"completed": 98, "total": 335, "current_title": "I Still..."}}

// Metadata parsing finished
{"type": "parsing", "phase": "parsing", "parsing": null}

// Status change
{"type": "status", "status": "completed", "message": "Done", "parsing": null}

// Error
{"type": "error", "message": "Task not found"}
```

**Messages sent by client:**

```json
// Keep-alive ping
{"type": "ping"}

// Server responds
{"type": "pong"}
```

---

## Static Files (Desktop Mode)

When running in desktop mode (`--desktop`), the API also serves the Next.js frontend build:

| Route | Serves |
|---|---|
| `GET /` | `src/frontend/out/index.html` |
| `GET /*` | `src/frontend/out/*` (SPA fallback) |

No separate frontend dev server needed.

---

## Quick Start

```bash
# Terminal 1: Start backend
python src/amdl/server.py

# Or start as desktop app (requires npm run build first)
python src/amdl/server.py --desktop

# Test health
curl http://127.0.0.1:8000/api/health

# Check dependencies
curl http://127.0.0.1:8000/api/dependencies

# Submit a download task
curl -X POST http://127.0.0.1:8000/api/tasks \
  -H "Content-Type: application/json" \
  -d '{"urls":["https://music.apple.com/us/album/xxx"],"cookies_path":"/path/to/cookies.txt"}'

# List tasks
curl http://127.0.0.1:8000/api/tasks

# Cancel a task
curl -X DELETE http://127.0.0.1:8000/api/tasks/task-abc123

# Clean temp
curl -X DELETE http://127.0.0.1:8000/api/temp
```
