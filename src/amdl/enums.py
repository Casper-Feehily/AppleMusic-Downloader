"""Download options exposed by AMDL."""

from enum import Enum

from gamdl.media import CoverFormat, LyricsFormat as SyncedLyricsFormat, MusicVideoCodec, SongCodec
from gamdl.media import UploadedVideoQuality as GamdlUploadedVideoQuality


class DownloadMode(str, Enum):
    # Accept historical task payloads while Gamdl uses its native streamer.
    NATIVE = "native"
    YTDLP = "ytdlp"
    NM3U8DLRE = "nm3u8dlre"


UploadedVideoQuality = Enum(
    "UploadedVideoQuality",
    {"BEST": "best", "ASK": "ask", **{quality.name: quality.value for quality in GamdlUploadedVideoQuality}},
    type=str,
)
PostQuality = UploadedVideoQuality
