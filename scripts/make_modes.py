"""Build side-by-side comparisons of the three modes on one example clip.

    python scripts/make_modes.py [examples/ai_dup_small.mp4] [--only grid|slow|strip ...]

Writes, next to the clip in examples/:

* compare-modes-<clip>.mp4       2x2 grid: original, remove, interpolate, blend (real time)
* compare-modes-<clip>-slow.mp4  the same grid at 0.25x speed with a frame counter and a
                                 coloured border on duplicate slots (original panel, red)
                                 and on synthesized slots (interpolate and blend, green)
* compare-modes-strip.png        a still strip of one duplicate run: the frame before, the
                                 duplicate slot and the frame after, one row per mode

All panels show the same input frame index n; the remove panel is shorter and then shows
"(ended)". The videos carry no container metadata and are written bitexact.
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from duplikay import DedupOptions, process_video
from duplikay.ffmpeg import find_binary
from duplikay.probe import probe
from duplikay.similarity import find_duplicates, sorted_frames

ROOT = Path(__file__).resolve().parent.parent
PW, PH, BAR = 480, 270, 30
BG = (15, 23, 42)
TEXT = (226, 232, 240)
DIM = (148, 163, 184)
RED = (239, 68, 68)
GREEN = (34, 197, 94)
MODES = ("remove", "interpolate", "blend")
SLOW = 4  # the slow clip plays at 1/SLOW speed


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def _decode(src: Path, dst: Path, scale: str | None = f"scale={PW}:{PH}") -> list[Path]:
    dst.mkdir()
    cmd = [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-i", str(src), "-fps_mode", "passthrough"]
    if scale:
        cmd += ["-vf", scale]
    subprocess.run(cmd + [str(dst / "f_%06d.png")], check=True)
    return sorted_frames(dst)


def _encode(frames_dir: Path, pattern: str, in_fps: str, out_fps: str, dst: Path, crf: int) -> None:
    subprocess.run(
        [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-y", "-framerate", in_fps,
         "-i", str(frames_dir / pattern), "-r", out_fps, "-c:v", "libx264", "-preset", "slow",
         "-crf", str(crf), "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-map_metadata", "-1",
         "-fflags", "+bitexact", "-flags:v", "+bitexact", str(dst)],
        check=True,
    )


class Material:
    """Decoded frames of the original and of the three mode outputs, plus the duplicate slots."""

    def __init__(self, clip: Path, td: Path):
        self.clip = clip
        self.info = probe(clip)
        self.fps = f"{self.info.fps.numerator}/{self.info.fps.denominator}"
        self.frames: dict[str, list[Path]] = {"original": _decode(clip, td / "original")}
        for mode in MODES:
            out = td / f"{mode}.mp4"
            process_video(clip, out, DedupOptions(mode=mode))
            self.frames[mode] = _decode(out, td / mode)
        full = _decode(clip, td / "full", scale=None)
        opts = DedupOptions()
        dropped = set(find_duplicates(full, hash_threshold=opts.hash_threshold,
                                      ssim_threshold=opts.ssim_threshold, history=opts.history))
        self.dups = [i for i, f in enumerate(full) if f in dropped]
        if len(self.frames["original"]) != len(self.frames["interpolate"]):
            raise RuntimeError("fill modes must keep the input frame count")

    def image(self, name: str, n: int, size: tuple[int, int] | None = None) -> Image.Image:
        with Image.open(self.frames[name][n]) as im:
            im = im.convert("RGB")
        return im.resize(size, Image.LANCZOS) if size else im


def _tag(d: ImageDraw.ImageDraw, right: int, y: int, text: str, colour, font) -> None:
    w = int(d.textlength(text, font=font)) + 14
    d.rectangle((right - w, y + 3, right - 4, y + BAR - 4), fill=colour)
    d.text((right - w + 7, y + 5), text, fill=(255, 255, 255), font=font)


def build_grid(mat: Material, td: Path, slow: bool) -> Path:
    """Render the 2x2 grid; with slow=True annotate counters and duplicate or synthesized slots."""
    clip = mat.clip
    labels = {"original": "original", "remove": "mode: remove",
              "interpolate": "mode: interpolate", "blend": "mode: blend"}
    order = ["original", "remove", "interpolate", "blend"]
    positions = [(0, 0), (PW, 0), (0, PH + BAR), (PW, PH + BAR)]
    total = len(mat.frames["original"])
    dups = set(mat.dups)
    outdir = td / ("grid_slow" if slow else "grid")
    outdir.mkdir()
    font = _font(18)
    small = _font(15)
    for n in range(total):
        canvas = Image.new("RGB", (PW * 2, (PH + BAR) * 2), BG)
        d = ImageDraw.Draw(canvas)
        for name, (x, y) in zip(order, positions, strict=True):
            seq = mat.frames[name]
            d.text((x + 8, y + 5), labels[name], fill=TEXT, font=font)
            if n >= len(seq):
                d.text((x + PW // 2 - 30, y + BAR + PH // 2), "(ended)", fill=DIM, font=font)
                continue
            canvas.paste(mat.image(name, n), (x, y + BAR))
            if not slow:
                continue
            counter = f"frame {n + 1}/{len(seq)}"
            d.text((x + 190, y + 7), counter, fill=DIM, font=small)
            colour = tag = None
            if name == "original" and n in dups:
                colour, tag = RED, "DUPLICATE"
            elif name in ("interpolate", "blend") and n in dups:
                colour, tag = GREEN, "SYNTHESIZED"
            if colour:
                _tag(d, x + PW, y, tag, colour, small)
                d.rectangle((x, y + BAR, x + PW - 1, y + BAR + PH - 1), outline=colour, width=7)
        canvas.save(outdir / f"g_{n + 1:06d}.png")
    if slow:
        dst = ROOT / "examples" / f"compare-modes-{clip.stem}-slow.mp4"
        in_fps = f"{mat.info.fps.numerator}/{mat.info.fps.denominator * SLOW}"
        _encode(outdir, "g_%06d.png", in_fps, mat.fps, dst, crf=29)  # each frame is held SLOW times
    else:
        dst = ROOT / "examples" / f"compare-modes-{clip.stem}.mp4"
        _encode(outdir, "g_%06d.png", mat.fps, mat.fps, dst, crf=24)
    return dst


def pick_run(mat: Material) -> int:
    """The duplicate slot with the most motion across it (neighbours differ most)."""
    n = len(mat.frames["original"])
    best, best_score = -1, -1.0
    for i in mat.dups:
        if i < 1 or i + 1 >= n or i - 1 in mat.dups or i + 1 in mat.dups:
            continue
        a = np.asarray(mat.image("original", i - 1), dtype=np.float32)
        b = np.asarray(mat.image("original", i + 1), dtype=np.float32)
        score = float(np.abs(a - b).mean())
        if score > best_score:
            best, best_score = i, score
    if best < 0:
        raise RuntimeError("no isolated duplicate slot found")
    return best


def build_strip(mat: Material) -> Path:
    """Still strip: frame before, duplicate slot, frame after; one row per mode."""
    i = pick_run(mat)
    cw, ch = 320, 180
    lab, gap, head = 152, 8, 40
    kept = [j for j in range(len(mat.frames["original"])) if j not in set(mat.dups)]
    p = kept.index(i - 1)  # position of the frame before in the remove output
    rows = [
        ("original", "original", [("original", i - 1), ("original", i), ("original", i + 1)]),
        ("remove", "remove", [("remove", p), None, ("remove", p + 1)]),
        ("interpolate", "interpolate", [("interpolate", i - 1), ("interpolate", i), ("interpolate", i + 1)]),
        ("blend", "blend", [("blend", i - 1), ("blend", i), ("blend", i + 1)]),
    ]
    heads = [f"frame {i} (kept)", f"frame {i + 1}: duplicate slot", f"frame {i + 2} (kept)",
             "slot minus frame before (x8)"]
    W = lab + 4 * (cw + gap)
    H = head + 4 * (ch + gap) + 34
    canvas = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(canvas)
    font, small = _font(18), _font(15)
    for c, text in enumerate(heads):
        d.text((lab + c * (cw + gap) + 4, 12), text, fill=TEXT, font=font)
    notes = {"original": "the repeated frame", "remove": "slot cut out",
             "interpolate": "motion-interpolated", "blend": "cross-fade"}
    for r, (name, label, cells) in enumerate(rows):
        y = head + r * (ch + gap)
        d.text((6, y + ch // 2 - 20), label, fill=TEXT, font=font)
        d.text((6, y + ch // 2 + 4), notes[name], fill=DIM, font=small)
        for c, cell in enumerate([*cells, None]):
            x = lab + c * (cw + gap)
            if c == 3:  # amplified difference between the slot and the frame before it
                if name == "remove":
                    d.rectangle((x, y, x + cw - 1, y + ch - 1), outline=DIM, width=2)
                    d.text((x + cw // 2 - 12, y + ch // 2 - 9), "n/a", fill=DIM, font=font)
                    continue
                a = np.asarray(mat.image(name, i - 1, (cw, ch)), dtype=np.float32)
                b = np.asarray(mat.image(name, i, (cw, ch)), dtype=np.float32)
                diff = np.clip(np.abs(a - b).mean(axis=2) * 8, 0, 255).astype(np.uint8)
                canvas.paste(Image.fromarray(diff).convert("RGB"), (x, y))
                border = RED if name == "original" else GREEN
                d.rectangle((x, y, x + cw - 1, y + ch - 1), outline=border, width=2)
                continue
            if cell is None:
                d.rectangle((x, y, x + cw - 1, y + ch - 1), outline=DIM, width=2)
                d.text((x + cw // 2 - 62, y + ch // 2 - 9), "no frame here", fill=DIM, font=font)
                continue
            canvas.paste(mat.image(cell[0], cell[1], (cw, ch)), (x, y))
            if c == 1:
                colour = RED if name == "original" else GREEN
                d.rectangle((x, y, x + cw - 1, y + ch - 1), outline=colour, width=5)
    foot = (f"Frames {i} and {i + 2} look the same in every row; only the slot differs. "
            "Red: repeated frame, green: synthesized. Black on the right means no change.")
    d.text((6, H - 26), foot, fill=DIM, font=small)
    dst = ROOT / "examples" / "compare-modes-strip.png"
    canvas.save(dst, optimize=True)
    return dst


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("clip", nargs="?", default=str(ROOT / "examples" / "ai_dup_small.mp4"))
    ap.add_argument("--only", nargs="+", choices=["grid", "slow", "strip"],
                    help="build only these outputs (default: all three)")
    args = ap.parse_args()
    clip = Path(args.clip)
    want = set(args.only or ["grid", "slow", "strip"])
    with tempfile.TemporaryDirectory() as td_name:
        td = Path(td_name)
        mat = Material(clip, td)
        outs = []
        if "grid" in want:
            outs.append(build_grid(mat, td, slow=False))
        if "slow" in want:
            outs.append(build_grid(mat, td, slow=True))
        if "strip" in want:
            outs.append(build_strip(mat))
    counts = ", ".join(f"{k} {len(v)}" for k, v in mat.frames.items())
    print(f"duplicate slots: {len(mat.dups)}; frames: {counts}")
    for o in outs:
        print(f"wrote {o.relative_to(ROOT)} ({o.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
