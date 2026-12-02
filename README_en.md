# AppleMusic Downloader

![GitHub Downloads (all assets, all releases)](https://img.shields.io/github/downloads/Casper-Feehily/AppleMusic-Downloader-enhanced/total?style=social&logo=GitHub)

[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)](https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced)
[![License: GPL v3 or later](https://img.shields.io/badge/License-GPLv3%2B-blue.svg)](LICENSE)

- [Chinese README](README.md)

---

AppleMusic Downloader downloads Apple Music songs, music videos, lyrics, and cover art. It can also download Apple Music's ALAC lossless source through a local wrapper-v2.

> This independently maintained project is based on [wenfeng110402/AppleMusic-Downloader](https://github.com/wenfeng110402/AppleMusic-Downloader).

The project offers two usage modes:

| Mode | Use Case |
|------|----------|
| **CLI** | Terminal users, install the CLI package from GitHub Releases |
| **Desktop App** | General users, download the packaged installer and run |

---

## Acknowledgments

This project is based on [wenfeng110402/AppleMusic-Downloader](https://github.com/wenfeng110402/AppleMusic-Downloader) and uses code from [gamdl (Glomatico's Apple Music Downloader)](https://github.com/glomatico/gamdl) and [yt-dlp](https://github.com/yt-dlp/yt-dlp). Thanks to the upstream project and all dependency contributors.

The upstream project is sponsored by [Hack Club](https://hackclub.com), a nonprofit community that supports open-source projects by high school students and young developers. [Support the upstream project](https://hcb.hackclub.com/donations/start/easttechcrew)

The upstream author also maintains [amll-PiP-player](https://github.com/wenfeng110402/amll-pip-player), which pairs local audio with TTML lyrics and displays them in picture-in-picture.

---

## Table of Contents

- [Installation](#installation)
  - [Method 1: pip install (recommended)](#method-1-pip-install-recommended)
  - [Method 2: Desktop installers](#method-2-desktop-installers)
  - [Method 3: From source](#method-3-from-source)
- [Download ALAC Lossless: Quick Start](#download-alac-lossless-quick-start)
  - [Get the Correct Apple Music APK](#get-the-correct-apple-music-apk)
  - [Deploy a Local wrapper-v2](#deploy-a-local-wrapper-v2)
  - [Sign In and Download](#sign-in-and-download)
- [CLI Usage](#cli-usage)
- [Developer API](#developer-api)
- [Desktop App](#desktop-app)
- [Requirements](#requirements)
- [Supported Link Types](#supported-link-types)
- [Project Structure](#project-structure)
- [License](#license)
- [Disclaimer](#disclaimer)

---

## Installation

### Method 1: pip install (recommended)

```bash
pip install --upgrade "https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced/releases/download/v2.4.20/applemusic_dl-2.4.20-py3-none-any.whl"
```

This fork publishes CLI packages with GitHub Releases; the same-named package on PyPI belongs to the upstream project.

Use the `amdl` command directly after installation:

```bash
amdl --help
```

For desktop GUI mode, install with desktop dependencies:

```bash
pip install --upgrade "applemusic-dl[desktop] @ https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced/releases/download/v2.4.20/applemusic_dl-2.4.20-py3-none-any.whl"
```

### Method 2: Desktop installers

Download the installer for your system from the [Releases](https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced/releases) page:

- Windows: run `AppleMusicDownloader-Setup-windows-x64.exe`
- Apple Silicon Mac: open `AppleMusicDownloader-macos-arm64.dmg` and drag the app into Applications
- Intel Mac: open `AppleMusicDownloader-macos-x64.dmg` and drag the app into Applications

When a new version is available, click the version at the bottom of the sidebar and choose **Update Now**. The desktop app downloads the matching installer from this fork's GitHub Releases, verifies GitHub's SHA-256 digest and shows progress. Once all queued downloads finish, it closes, installs and reopens automatically, preserving settings and music. **Continue in Background** hides the dialog while the update continues.

One-click updates support installed Windows x64 and Apple Silicon macOS apps in writable locations. Move the Mac app out of the DMG first. Missing checksums, network errors or failed verification stop the update and leave manual download available. macOS replacement failures attempt to restore and reopen the previous app; Windows installation errors are logged under `updates` in the app data directory. Older versions need one manual installation of a version containing this feature before they can update themselves.

Windows and macOS installers bundle FFmpeg and ffprobe, so no first-launch download is required. The binary comes from pinned [eugeneware/ffmpeg-static b6.1.1](https://github.com/eugeneware/ffmpeg-static/releases/tag/b6.1.1); license and build information are included under `third_party/ffmpeg/`. See [FFmpeg Legal](https://ffmpeg.org/legal.html) for source and distribution details.

### Method 3: From source

```bash
git clone https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced.git
cd AppleMusic-Downloader-enhanced
pip install -e ".[desktop]"
```

---

## Download ALAC Lossless: Quick Start

ALAC is a lossless source codec served by Apple Music; it is not created by converting AAC to FLAC. It requires a local [wrapper-v2](https://github.com/glomatico/wrapper-v2); Cookies mode downloads AAC only.

You need an active Apple Music subscription, Docker, FFmpeg, and a local wrapper-v2. In the desktop app, select **Wrapper v2** and **ALAC Lossless**. The Wrapper HTTP address is restricted to `localhost`, `127.0.0.1`, or `::1`.

### Get the Correct Apple Music APK

wrapper-v2 upstream currently validates **Apple Music for Android 3.6.0-beta, build 1109**. Obtain this `.apk` or `.apkm` legally yourself; neither this project nor wrapper-v2 provides, links to, or distributes APKs or Apple native libraries.

The APK architecture must match the wrapper build target: use `x86_64` for Intel / AMD 64-bit computers, and `arm64-v8a` for Apple Silicon, Linux ARM, or Windows on ARM. Follow the [wrapper-v2 setup guide](https://github.com/glomatico/wrapper-v2/tree/1.0.1).

### Deploy a Local wrapper-v2

This source version supports compatible **stable Wrapper v2 1.x releases** at `http://127.0.0.1:8080` by default. On Apple Silicon macOS, **Settings → Local Wrapper Setup** reuses compatible installations and installs **1.0.1** on a fresh setup. To install it, start Docker Desktop and select a compatible APK or APKM.

On Windows, enable Docker Desktop WSL Integration and run these commands from Bash in WSL2. On macOS and Linux, run them in your terminal.

```bash
git clone --branch 1.0.1 --depth 1 https://github.com/glomatico/wrapper-v2.git
cd wrapper-v2
bash tools/build-docker.sh /path/to/apple-music.apkm
docker compose up -d
curl --noproxy '*' -fsS http://127.0.0.1:8080/info
```

The build script defaults to your host architecture. Append `--arch arm64-v8a` to build explicitly for ARM64. WSL2 can access your Windows APK or APKM via `/mnt/c/Users/...`.

For an existing manual installation, preserve its session directory and device identity. Follow upstream's migration steps to reuse `WRAPPER_DATA_DIR` and `WRAPPER_DEVICE_INFO`. If you cannot connect, run `docker compose ps` and `docker compose logs --tail=100 wrapper` to check the container and its port. [Wrapper v2 1.0.1 deployment guide](https://github.com/glomatico/wrapper-v2/tree/1.0.1)

### Sign In and Download

1. Start the desktop app. In **Account Settings**, select **Wrapper v2** and use `http://127.0.0.1:8080`.
2. Check status, then sign in with your Apple ID and complete 2FA on the same page.
3. On the download page, choose **ALAC Lossless** as the source quality and submit an Apple Music link.

Passwords and 2FA codes are used for a single login request only, and are not written to settings or task logs. Successful ALAC tracks keep the `.m4a` container without re-encoding; unavailable ALAC falls back to AAC and reports the actual codec in the task log. Post-download FLAC or MP3 options only re-encode audio and cannot turn AAC into true lossless audio.

Verify a completed download with `ffprobe`:

```bash
ffprobe -v error -select_streams a:0 \
  -show_entries stream=codec_name -of default=nw=1 downloaded-file.m4a
# Expected: codec_name=alac
```

The CLI can use wrapper too:

```bash
amdl rip --auth-mode wrapper \
  --wrapper-url http://127.0.0.1:8080 \
  --song-codec-priority alac,aac \
  "https://music.apple.com/..."
```

---

## CLI Usage

The CLI uses Gamdl 4 download options and YAML configuration. Common AMDL switches such as `-c`, `-o`, and `--output-layout` are still available. Migrate existing Gamdl INI settings to YAML using the upstream guide. [Gamdl 4 migration notes](https://github.com/glomatico/gamdl/blob/v4.1.1/CHANGELOG.md#upgrading-from-3x)

```bash
# View help
amdl --help

# Download a single track (Cookies mode downloads AAC)
amdl -c /path/to/cookies.txt "https://music.apple.com/us/album/left-and-right/1630451412?i=1630451413"

# Download an entire album
amdl -c /path/to/cookies.txt "https://music.apple.com/us/album/left-and-right/1630451412"

# Download a complete playlist
amdl -c /path/to/cookies.txt \
  "https://music.apple.com/us/playlist/playlist-name/pl.1234567890abcdef1234567890abcdef"

# Specify output directory
amdl -c /path/to/cookies.txt -o "./My Music" "https://music.apple.com/..."
```

Use `--output-layout` to choose the folder structure. The default, `artist_album`, uses artist and album folders or your configured templates. `artist` uses one folder per track artist. `flat` saves files directly to the directory set by `-o`. Artist-only and flat layouts use track titles and add `（1）`, `（2）`, and so on for duplicate names.

```bash
amdl -c /path/to/cookies.txt -o "./My Music" --output-layout flat "https://music.apple.com/..."
```

---

## Developer API

This README is for download users. API endpoints, deployment, and examples are in [docs/api.md](docs/api.md).

---

## Desktop App

In desktop mode, the backend service and frontend Web UI are integrated in a single window:

```bash
# Launch desktop app
python -m amdl --desktop

# Or simply launch (auto-detect)
python -m amdl
```

The desktop app is built on pywebview and works on Windows, macOS, and Linux.

In the download screen, choose **Folder structure** to organize downloads by artist and album, by artist only, or directly in the output folder. The last two options use track titles and add `（1）`, `（2）`, and so on for duplicate names.

To download updates to a playlist, choose your previous download folder under **Incremental download**. The app checks song tags in that folder and its subfolders, skips songs it finds, and saves missing songs to **Output Folder**. Both fields can point to the same folder. Clear the incremental folder to use regular downloading.

> **🐧 Linux users**: pywebview on Linux requires Qt WebEngine. Before launching desktop mode, install the system dependencies:
> ```bash
> sudo apt update && sudo apt install -y python3-pyqt5 python3-pyqt5.qtwebengine libqt5webkit5-dev
> pip install pywebview[qt]
> ```














> **🍎 macOS users**: Files downloaded from Releases are flagged with a quarantine attribute by macOS. Remove it before first launch:
>
> **.app (Desktop app)**:
> ```bash
> sudo xattr -cr /Applications/AppleMusicDownloader.app
> ```
> Or right-click → Open (instead of double-clicking), then click "Open" in the dialog.
>
> **CLI binary**:
> ```bash
> chmod +x ./AppleMusicDownloader
> sudo xattr -cr ./AppleMusicDownloader
> ```

> **🪟 Windows users**: A console window will appear alongside the desktop app to display runtime logs. **Do not close this console window**, or the application will stop working.

## Requirements

### Required

- Python 3.10 or higher (Python 3.11+ recommended; Python 3.10 is deprecated by some dependencies)
- A valid Apple Music subscription
- A local wrapper-v2 or a Netscape-format cookies file
- FFmpeg (bundled in the Windows and Apple Silicon macOS desktop installers; install it yourself for CLI or source use)

**Obtaining a cookies file:**

- Firefox users: Use the [Export Cookies](https://addons.mozilla.org/firefox/addon/export-cookies-txt/) extension
- Chromium users: Use the [Open Cookies.txt](https://chromewebstore.google.com/detail/open-cookiestxt/gdocmgbfkjnnpapoeobnolbbkoibbcif) extension

**Installing FFmpeg for CLI or source use:**

- macOS: `brew install ffmpeg`
- Linux: `apt install ffmpeg` / `pacman -S ffmpeg`
- Windows: Download from [ffmpeg.org](https://ffmpeg.org/)

### Optional


---

## Supported Link Types

- Singles
- Albums
- Playlists
- Music Videos
- Artist Profiles
- Post Videos

> **💡 About codec selection**: When selecting Atmos or AC3 in the settings, the downloader will automatically fall back to AAC stereo if the track is not available in the selected format. Not all songs have Atmos/AC3 versions (typically only songs released after 2021). Only tracks marked with "Dolby Atmos" in Apple Music support Atmos downloads.

---

## Project Structure

```
AppleMusic-Downloader/
├── src/
│   ├── amdl/              # Python backend package
│   │   ├── server.py      # FastAPI server entry point
│   │   ├── cli.py         # CLI entry point
│   │   ├── core_downloader.py  # Core download logic
│   │   ├── task_manager.py     # Task queue management
│   │   ├── converter.py        # Format conversion
│   │   └── ...
│   └── frontend/           # Next.js frontend
│       ├── app/
│       │   ├── components/  # Frontend components
│       │   ├── service.tsx  # API client wrapper
│       │   └── i18n.tsx     # Internationalization
│       └── next.config.ts
├── docs/
│   └── api.md             # API documentation
├── pyproject.toml          # Package configuration
└── README.md
```

---

## License

This project is licensed under the **GNU General Public License, version 3 or later (GPL-3.0-or-later)**. You may redistribute and modify it under the terms of the GNU GPL as published by the Free Software Foundation, either version 3 or, at your option, any later version. See [LICENSE](LICENSE) for the full terms.

This project is distributed without any warranty, including the implied warranties of merchantability or fitness for a particular purpose. See the GNU GPL for details.

Third-party code and dependencies remain subject to their respective licenses.

---

## Disclaimer

This tool is for educational and research purposes only. Any use that violates laws or infringes on the rights of others is strictly prohibited.

1. This project does not directly provide or store any copyrighted content. Users must independently provide valid credentials (e.g., a valid Apple Music subscription and cookies file) to use its features.
2. The development team assumes no responsibility for how users use this tool. Any legal or copyright disputes arising from its use are the sole responsibility of the user.
3. This project is implemented based on code from [gamdl](https://github.com/glomatico/gamdl) and [yt-dlp](https://github.com/yt-dlp/yt-dlp) and is not directly affiliated with the original projects' authors. If there are any objections, please contact us for assistance.
4. Users must ensure compliance with local laws and regulations when using this tool.

By using this tool, you agree to comply with all applicable laws and assume full responsibility for your actions.
