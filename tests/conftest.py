"""Shared fixtures. Test clips are generated on the fly with ffmpeg and Pillow."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

EXAMPLE_CLIP = Path(__file__).resolve().parent.parent / "examples" / "ai_dup_small.mp4"

requires_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def draw_frame(i: int, size: tuple[int, int] = (320, 180)) -> Image.Image:
    """A frame with a square whose position depends on *i* (genuine motion)."""
    img = Image.new("RGB", size, (24, 28, 40))
    d = ImageDraw.Draw(img)
    x = 10 + (i * 23) % (size[0] - 60)
    y = 20 + (i * 11) % (size[1] - 60)
    d.rectangle([x, y, x + 40, y + 40], fill=(230, 120, 40))
    d.ellipse([size[0] - 70, 10, size[0] - 20, 60], fill=(60, 160, 220))
    return img


def write_clip(path: Path, pattern: list[int], fps: int = 24, size=(320, 180)) -> Path:
    """Encode a clip whose frame *k* shows motion state *pattern[k]*.

    Repeating a state in *pattern* creates an exact duplicate frame (before
    lossy encoding), which is what the pipeline must remove.
    """
    frames = path.parent / f"{path.stem}_src"
    frames.mkdir(parents=True, exist_ok=True)
    for k, state in enumerate(pattern, start=1):
        draw_frame(state, size).save(frames / f"{k:06d}.png")
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-framerate", str(fps), "-i", str(frames / "%06d.png"),
            "-c:v", "libx264", "-crf", "20",
            # yuv420p needs even dimensions; odd test sizes use 4:4:4
            "-pix_fmt", "yuv420p" if size[0] % 2 == 0 and size[1] % 2 == 0 else "yuv444p",
            str(path),
        ],
        check=True,
    )
    shutil.rmtree(frames)
    return path


@pytest.fixture
def dup_clip(tmp_path: Path) -> Path:
    """24 fps, 40 frames: 20 motion states, every state shown twice."""
    pattern = [i // 2 for i in range(40)]
    return write_clip(tmp_path / "dup.mp4", pattern)


@pytest.fixture
def clean_clip(tmp_path: Path) -> Path:
    """24 fps, 30 frames, every frame different."""
    return write_clip(tmp_path / "clean.mp4", list(range(30)))
