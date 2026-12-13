
"""Build a 2x2 comparison of the three modes on one example clip.

    python scripts/make_modes.py [examples/ai_dup_small.mp4]

Writes examples/compare-modes-<clip>.mp4: original (top left), mode remove (top right),
mode interpolate (bottom left) and mode blend (bottom right). All panels play at the
clip's frame rate and show the same moment in time; the remove panel ends early and
then shows "(ended)". The file carries no container metadata and is written bitexact.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from duplikay import DedupOptions, process_video
from duplikay.ffmpeg import find_binary
from duplikay.probe import probe
from duplikay.similarity import sorted_frames

ROOT = Path(__file__).resolve().parent.parent
PW, PH, BAR = 480, 270, 30
BG = (15, 23, 42)


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def _decode(src: Path, dst: Path) -> list[Path]:
    dst.mkdir()
    subprocess.run(
        [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-i", str(src), "-fps_mode", "passthrough",
         "-vf", f"scale={PW}:{PH}", str(dst / "f_%06d.png")],
        check=True,
    )
    return sorted_frames(dst)


def build(clip: Path) -> Path:
    info = probe(clip)
    fps = f"{info.fps.numerator}/{info.fps.denominator}"
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        panels = [("original", clip)]
        for mode in ("remove", "interpolate", "blend"):
            out = td / f"{mode}.mp4"
            process_video(clip, out, DedupOptions(mode=mode))
            panels.append((f"mode: {mode}", out))
        frames = [_decode(p, td / name.split(":")[-1].strip()) for name, p in panels]
        total = len(frames[0])
        outdir = td / "grid"
        outdir.mkdir()
        font = _font(18)
        positions = [(0, 0), (PW, 0), (0, PH + BAR), (PW, PH + BAR)]
        for n in range(total):
            canvas = Image.new("RGB", (PW * 2, (PH + BAR) * 2), BG)
            d = ImageDraw.Draw(canvas)
            for (label, _), seq, (x, y) in zip(panels, frames, positions, strict=True):
                d.text((x + 8, y + 5), label, fill=(226, 232, 240), font=font)
                if n < len(seq):
                    with Image.open(seq[n]) as im:
                        canvas.paste(im.convert("RGB"), (x, y + BAR))
                else:
                    d.text((x + PW // 2 - 30, y + BAR + PH // 2), "(ended)", fill=(148, 163, 184), font=font)
            canvas.save(outdir / f"g_{n + 1:06d}.png")
        dst = ROOT / "examples" / f"compare-modes-{clip.stem}.mp4"
        subprocess.run(
            [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-y", "-framerate", fps,
             "-i", str(outdir / "g_%06d.png"), "-c:v", "libx264", "-preset", "slow", "-crf", "24",
             "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-map_metadata", "-1",
             "-fflags", "+bitexact", "-flags:v", "+bitexact", str(dst)],
            check=True,
        )
    counts = ", ".join(f"{label} {len(seq)}" for (label, _), seq in zip(panels, frames, strict=True))
    print(f"wrote {dst.relative_to(ROOT)} ({dst.stat().st_size / 1e6:.2f} MB): {counts}")
    return dst


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "examples" / "ai_dup_small.mp4")

