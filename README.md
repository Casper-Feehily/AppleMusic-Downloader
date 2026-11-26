# AppleMusic Downloader

![GitHub Downloads (all assets, all releases)](https://img.shields.io/github/downloads/Casper-Feehily/AppleMusic-Downloader-enhanced/total?style=social&logo=GitHub)

[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/downloads/)
[![Platform](<https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey>)](https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced)
[![License: GPL v3 or later](https://img.shields.io/badge/License-GPLv3%2B-blue.svg)](LICENSE)

- [English README](README_en.md)

---

AppleMusic Downloader 是一个 Apple Music 下载工具，支持歌曲、音乐视频、歌词和封面下载，也可通过本机 wrapper-v2 下载 Apple Music 提供的 ALAC 无损音频。

> 本仓库为独立维护的项目，基于 [wenfeng110402/AppleMusic-Downloader](https://github.com/wenfeng110402/AppleMusic-Downloader) 开发。

项目提供两种使用方式：

| 方式                 | 适用场景                                                 |
| -------------------- | -------------------------------------------------------- |
| **CLI 命令行** | 终端用户，使用 GitHub Release 中的 CLI 安装包 |
| **桌面应用**   | 普通用户，下载打包好的安装程序直接使用                   |

---

## 致谢

本项目基于 [wenfeng110402/AppleMusic-Downloader](https://github.com/wenfeng110402/AppleMusic-Downloader) 开发，并使用了 [gamdl (Glomatico&#39;s Apple Music Downloader)](https://github.com/glomatico/gamdl) 和 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 的代码。感谢原项目及所有依赖项目的贡献者。

上游项目由 [Hack Club](https://hackclub.com) 赞助。Hack Club 是一个为高中生和青年开发者提供开源项目支持的非营利社区。 [赞助上游项目](https://hcb.hackclub.com/donations/start/easttechcrew)

上游作者还维护了 [amll-PiP-player](https://github.com/wenfeng110402/amll-pip-player)，可以为本地音频配对 TTML 歌词并以画中画显示。

---

## 目录

- [安装方式](#安装方式)
  - [方式一：pip 安装（推荐）](#方式一pip-安装推荐)
  - [方式二：桌面安装包](#方式二桌面安装包)
  - [方式三：从源码运行](#方式三从源码运行)
- [下载 ALAC 无损：快速开始](#下载-alac-无损快速开始)
  - [准备正确的 Apple Music APK](#准备正确的-apple-music-apk)
  - [部署本机 wrapper-v2](#部署本机-wrapper-v2)
  - [在本项目中登录并下载](#在本项目中登录并下载)
- [CLI 命令行使用](#cli-命令行使用)
- [开发者 API](#开发者-api)
- [桌面应用](#桌面应用)
- [环境要求](#环境要求)
- [支持的链接类型](#支持的链接类型)
- [项目结构](#项目结构)
- [免责声明](#免责声明)

---

## 安装方式

### 方式一：pip 安装（推荐）

```bash
pip install --upgrade "https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced/releases/download/v2.4.19/applemusic_dl-2.4.19-py3-none-any.whl"
```

本增强版的 CLI 安装包随 GitHub Release 发布；PyPI 上的同名包属于原项目。

安装后可直接使用 `amdl` 命令：

```bash
amdl --help
```

如果需要桌面 GUI 模式，请安装带桌面依赖的版本：

```bash
pip install --upgrade "applemusic-dl[desktop] @ https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced/releases/download/v2.4.19/applemusic_dl-2.4.19-py3-none-any.whl"
```

### 方式二：桌面安装包

从 [Releases](https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced/releases) 页面下载对应系统的安装包：

- Windows：运行 `AppleMusicDownloader-Setup-windows-x64.exe`
- Apple Silicon Mac：打开 `AppleMusicDownloader-macos-arm64.dmg`，将应用拖入“应用程序”
- Intel Mac：打开 `AppleMusicDownloader-macos-x64.dmg`，将应用拖入“应用程序”

桌面版发现新版本后，可点击左侧底部版本号，在更新弹窗中选择「一键更新」。程序会从本增强版 GitHub Releases 下载对应系统的安装包，核对 GitHub 提供的 SHA-256 校验值并显示进度；下载任务全部结束后自动关闭、安装并重新打开，保留设置和已下载的音乐。更新进行时可选择「后台继续」。

一键更新适用于 Windows x64 和 Apple Silicon macOS 已安装的桌面应用，应用所在目录需要可写；Mac 请先将应用移出 DMG。没有校验值、网络失败或校验不通过时会停止更新并显示错误，仍可使用「前往下载更新」手动下载安装包。macOS 安装失败时会尝试恢复并打开旧版应用；Windows 安装错误会保存在应用数据目录 `updates` 下的日志中。旧版程序需要先手动安装一次包含本功能的新版，之后才能一键更新。

Windows 和 macOS 安装包已内置 FFmpeg 和 ffprobe，无需首次启动下载。二进制来自固定的 [eugeneware/ffmpeg-static b6.1.1](https://github.com/eugeneware/ffmpeg-static/releases/tag/b6.1.1)；许可证与构建说明位于安装包的 `third_party/ffmpeg/`，源码与分发说明见 [FFmpeg Legal](https://ffmpeg.org/legal.html)。

### 方式三：从源码运行

```bash
git clone https://github.com/Casper-Feehily/AppleMusic-Downloader-enhanced.git
cd AppleMusic-Downloader-enhanced
pip install -e ".[desktop]"
```

---

## 下载 ALAC 无损：快速开始

ALAC 不是“转换成 FLAC”得到的格式，而是 Apple Music 直接提供的无损源。它必须使用本机 [wrapper-v2](https://github.com/glomatico/wrapper-v2)；Cookies 模式只能下载 AAC。

需要准备：有效的 Apple Music 订阅、Docker、FFmpeg，以及一个本机 wrapper-v2。Windows/macOS/Linux 的桌面端都在下载页选择 **Wrapper v2** 和 **ALAC 无损** 即可；Wrapper 的 HTTP 地址只允许 `localhost`、`127.0.0.1` 或 `::1`。

### 准备正确的 Apple Music APK

wrapper-v2 上游当前验证的版本是 **Apple Music for Android 3.6.0-beta，build 1109**。请自行合法取得该版本的 `.apk` 或 `.apkm`；本项目和 wrapper-v2 都不提供、链接或分发 APK 与 Apple 原生库。

APK 内的架构必须和 wrapper 的构建目标一致，不能混用：Intel / AMD 64 位电脑用 `x86_64`，Apple Silicon、Linux ARM 或 Windows on ARM 用 `arm64-v8a`。请以 [wrapper-v2 的安装说明](https://github.com/glomatico/wrapper-v2/tree/1.0.0#getting-started) 为准。

### 部署本机 wrapper-v2

源码版使用 **Wrapper v2 1.0.0**，默认地址为 `http://127.0.0.1:8080`。Apple Silicon macOS 桌面端可在“设置 → 本机 Wrapper 配置”中一键部署。先启动 Docker Desktop，再选择符合要求的 APK 或 APKM。

Windows 可在开启 Docker Desktop WSL Integration 后，从 WSL2 的 Bash 运行下列命令。macOS 和 Linux 可直接在终端运行。

```bash
git clone --branch 1.0.0 --depth 1 https://github.com/glomatico/wrapper-v2.git
cd wrapper-v2
bash tools/build-docker.sh /绝对路径/apple-music.apkm
docker compose up -d
curl --noproxy '*' -fsS http://127.0.0.1:8080/info
```

构建脚本默认选用主机架构。需要显式构建 ARM64 镜像时，在构建命令末尾加 `--arch arm64-v8a`。WSL2 可通过 `/mnt/c/Users/...` 引用 Windows 中的 APK/APKM。

旧版 Wrapper 的会话目录和设备标识应保留。手动升级已有部署时，按上游说明复用原来的 `WRAPPER_DATA_DIR` 和 `WRAPPER_DEVICE_INFO`。如遇连接问题，用 `docker compose ps` 和 `docker compose logs --tail=100 wrapper` 核对容器及端口。 [Wrapper v2 1.0.0 部署说明](https://github.com/glomatico/wrapper-v2/tree/1.0.0#getting-started)

### 在本项目中登录并下载

1. 启动桌面应用，进入 **Account Settings**，选择 **Wrapper v2**，填写默认地址 `http://127.0.0.1:8080`。
2. 点击状态检测；服务已就绪后，在同一页完成 Apple ID 登录和 2FA。
3. 回到下载页，将“源音质”选为 **ALAC 无损**，提交 Apple Music 链接。

密码和验证码只用于一次登录请求，不会写入设置或任务日志。ALAC 曲目会保留 `.m4a` 容器且不二次转码；未提供 ALAC 的曲目会自动回退 AAC，并在任务日志中写明实际 codec。“下载后转换”里的 FLAC、MP3 等只是重新编码，不能把 AAC 变成真正无损。

用 `ffprobe` 确认结果：

```bash
ffprobe -v error -select_streams a:0 \
  -show_entries stream=codec_name -of default=nw=1 下载的文件.m4a
# 预期：codec_name=alac
```

CLI 也可使用 wrapper：

```bash
amdl rip --auth-mode wrapper \
  --wrapper-url http://127.0.0.1:8080 \
  --song-codec-priority alac,aac \
  "https://music.apple.com/..."
```

---

## CLI 命令行使用

CLI 使用 Gamdl 4 的下载选项和 YAML 配置。旧版常用的 `-c`、`-o` 和 `--output-layout` 调用仍可使用。现有 Gamdl INI 配置需按上游说明迁移。 [Gamdl 4 迁移说明](https://github.com/glomatico/gamdl/blob/v4.1.1/CHANGELOG.md#upgrading-from-3x)

```bash
# 查看帮助
amdl rip --help

# 下载单曲（Cookies 模式下载 AAC）
amdl -c /path/to/cookies.txt "https://music.apple.com/cn/album/left-and-right/1630451412?i=1630451413"

# 下载整张专辑
amdl -c /path/to/cookies.txt "https://music.apple.com/cn/album/left-and-right/1630451412"

# 下载完整播放列表（自动展开并下载全部可用歌曲）
amdl -c /path/to/cookies.txt \
  "https://music.apple.com/cn/playlist/playlist-name/pl.1234567890abcdef1234567890abcdef"

# 指定输出目录
amdl -c /path/to/cookies.txt -o "./My Music" "https://music.apple.com/..."
```

目录结构由 `--output-layout` 控制。默认 `artist_album` 沿用歌手 / 专辑和自定义模板。`artist` 只建歌手文件夹，`flat` 直接保存到 `-o` 指定的目录。后两种方式使用歌名，遇到重名时才加 `（1）`、`（2）`。

```bash
amdl -c /path/to/cookies.txt -o "./My Music" --output-layout flat "https://music.apple.com/..."
```

---

## 开发者 API

README 保留面向下载使用者的说明；接口、部署和调用示例见 [docs/api.md](docs/api.md)。

---

## 桌面应用

在桌面模式下，后端服务和前端 Web UI 集成在同一个窗口中：

```bash
# 启动桌面应用
python -m amdl --desktop

# 或直接启动（自动检测）
python -m amdl
```

桌面应用基于 pywebview，在 Windows、macOS、Linux 上均可用。

下载页的 **目录结构** 可选歌手 / 专辑、仅按歌手或直接保存到输出目录。后两种方式用歌名保存，遇到重名时依次加上 `（1）`、`（2）`。

下载旧歌单的更新时，在下载页的 **增量下载** 一栏选择上次下载的文件夹。程序会检查该目录及其子目录中的歌曲标签，跳过已存在的歌曲，并把缺少的歌曲保存到 **输出目录**。两个目录可以选同一个，清空增量下载目录即可按普通模式下载。

> **🐧 Linux 用户请注意**：pywebview 在 Linux 上依赖 Qt WebEngine，启动桌面模式前需要先安装系统依赖：
>
> ```bash
> sudo apt update && sudo apt install -y python3-pyqt5 python3-pyqt5.qtwebengine libqt5webkit5-dev
> pip install pywebview[qt]
> ```

> **🍎 macOS 用户请注意**：从 Releases 下载的文件会被 macOS 添上隔离标记（quarantine flag），首次运行前需要解除：
>
> **.app 桌面应用**：
> ```bash
> sudo xattr -cr /Applications/AppleMusicDownloader.app
> ```
> 或者右键 → 打开（而非双击），在弹出的对话框中点击「打开」。
>
> **CLI 命令行二进制**：
> ```bash
> chmod +x ./AppleMusicDownloader
> sudo xattr -cr ./AppleMusicDownloader
> ```

> **🪟 Windows 用户请注意**：启动桌面应用后会同时弹出一个控制台窗口，用于显示运行日志。**请勿关闭该控制台窗口**，关闭后程序将无法正常工作。

---

## 环境要求

### 必需

- Python 3.10 或更高版本（推荐 Python 3.11+；Python 3.10 已被部分依赖标记为即将弃用）
- 有效的 Apple Music 订阅
- 本机 wrapper-v2，或 Netscape 格式的 Cookies 文件
- FFmpeg（Windows 与 Apple Silicon macOS 桌面安装包已内置；命令行或源码运行需自行安装）

**获取 Cookies 文件：**

- Firefox 用户：使用 [Export Cookies](https://addons.mozilla.org/firefox/addon/export-cookies-txt/) 扩展
- Chromium 用户：使用 [Open Cookies.txt](https://chromewebstore.google.com/detail/open-cookiestxt/gdocmgbfkjnnpapoeobnolbbkoibbcif) 扩展

**命令行或源码运行安装 FFmpeg：**

- macOS: `brew install ffmpeg`
- Linux: `apt install ffmpeg` / `pacman -S ffmpeg`
- Windows: 从 [ffmpeg.org](https://ffmpeg.org/) 下载

### 可选


---

## 支持的链接类型

- 单曲
- 专辑
- 播放列表
- 音乐视频
- 艺术家主页
- 帖子视频

> **💡 关于编码格式**：设置中选择 Atmos 或 AC3 编码时，如果该曲目没有对应的编码版本，下载器会自动降级到 AAC 立体声。并非所有歌曲都有 Atmos/AC3 版本（通常仅 2021 年后发行的部分歌曲支持），Apple Music 客户端中带有「Dolby Atmos」标志的歌曲才支持 Atmos 下载。

---

## 项目结构

```
AppleMusic-Downloader/
├── src/
│   ├── amdl/              # Python 后端包
│   │   ├── server.py      # FastAPI 服务入口
│   │   ├── cli.py         # CLI 命令行入口
│   │   ├── core_downloader.py  # 下载核心逻辑
│   │   ├── task_manager.py     # 任务队列管理
│   │   ├── converter.py        # 格式转换
│   │   └── ...
│   └── frontend/           # Next.js 前端
│       ├── app/
│       │   ├── components/  # 前端组件
│       │   ├── service.tsx  # API 调用封装
│       │   └── i18n.tsx     # 国际化
│       └── next.config.ts
├── docs/
│   └── api.md             # API 文档
├── pyproject.toml          # 包配置
└── README.md
```

---

## 免责声明

本工具仅供学习与研究使用，严禁将其用于任何违反法律法规或侵犯他人权益的用途。

1. 本项目不直接提供或存储任何受版权保护的内容，用户需自行提供合法的凭证（如有效的 Apple Music 订阅和 Cookies 文件）以使用相关功能。
2. 本人不对用户如何使用本工具承担任何责任，因使用本工具产生的任何法律或版权争议，均由用户自行承担。
3. 本项目基于 [wenfeng110402/AppleMusic-Downloader](https://github.com/wenfeng110402/AppleMusic-Downloader) 开发，并使用 [gamdl](https://github.com/glomatico/gamdl) 和 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 的代码；与原项目及依赖项目的作者无直接关联。
4. 用户在使用本工具时，应自行确保符合当地相关法律法规。

By using this tool, you agree to comply with all applicable laws and assume full responsibility for your actions.
