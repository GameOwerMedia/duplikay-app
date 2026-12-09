"""Read the basic properties of a video stream with ffprobe."""

from __future__ import annotations

import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from .ffmpeg import find_binary, run


@dataclass(frozen=True)
class VideoInfo:
    """Properties of the first video stream of a file."""

    width: int
    height: int
    fps: Fraction
    frames: int
    duration: float
    has_audio: bool


def _rate(value: str | None) -> Fraction:
    if not value or value in {"0/0", "0"}:
        return Fraction(0)
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def probe(path: str | Path) -> VideoInfo:
    """Return :class:`VideoInfo` for *path*.

    The frame count is measured by counting packets, which is exact for the
    common constant-frame-rate containers (MP4, MOV, MKV, WebM).
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Input file not found: {path}")
    out = run(
        [
            find_binary("ffprobe"),
            "-v", "error",
            "-count_packets",
            "-show_entries",
            "stream=codec_type,width,height,avg_frame_rate,r_frame_rate,nb_read_packets"
            ":format=duration",
            "-of", "json",
            str(path),
        ]
    )
    data = json.loads(out or "{}")
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise ValueError(f"No video stream found in {path.name}")
    fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate"))
    if fps <= 0:
        raise ValueError(f"Could not determine the frame rate of {path.name}")
    return VideoInfo(
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        fps=fps,
        frames=int(video.get("nb_read_packets") or 0),
        duration=float((data.get("format") or {}).get("duration") or 0.0),
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
    )
