"""Build before/after material for a clip: a side-by-side video, a GIF and a strip of removed frames.

    python scripts/make_compare.py examples/fox_walk.mp4 [more clips]

Writes next to the repository's assets:
  examples/compare-<clip>.mp4   original (left, removed frames outlined in red) and cleaned (right)
  assets/compare-<clip>.gif     the first seconds of the same, small
  assets/removed-<clip>.png     for the first removed frames: previous frame, removed frame,
                                and their difference amplified 12 times
Both sides play at the clip's frame rate, so the cleaned side ends earlier.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

from duplikay.ffmpeg import find_binary
from duplikay.pipeline import DedupOptions, process_video
from duplikay.probe import probe
from duplikay.similarity import find_duplicates, sorted_frames

ROOT = Path(__file__).resolve().parent.parent
PANEL_W, PANEL_H = 640, 360


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def _decode(src: Path, dst: Path, scale: bool) -> list[Path]:
    cmd = [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-i", str(src), "-fps_mode", "passthrough"]
    if scale:
        cmd += ["-vf", f"scale={PANEL_W}:{PANEL_H}"]
    subprocess.run(cmd + [str(dst / "f_%06d.png")], check=True)
    return sorted_frames(dst)


def build(clip: Path) -> None:
    stem = clip.stem
    opts = DedupOptions(mpdecimate=False)  # so removed-frame numbers refer to the original frames
    info = probe(clip)
    fps = f"{info.fps.numerator}/{info.fps.denominator}"
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "full").mkdir()
        (td / "orig").mkdir()
        (td / "clean").mkdir()
        (td / "out").mkdir()
        full = _decode(clip, td / "full", scale=False)
        dropped = find_duplicates(
            full, hash_threshold=opts.hash_threshold, ssim_threshold=opts.ssim_threshold, history=opts.history
        )
        dropped_set = set(dropped)
        removed_idx = [i for i, f in enumerate(full) if f in dropped_set]
        cleaned = td / "cleaned.mp4"
        res = process_video(clip, cleaned, opts)
        if res.frames_out != len(full) - len(removed_idx):
            raise RuntimeError("pipeline and frame list disagree")

        # removed-frame strip: previous frame, removed frame, amplified difference
        tile_w, tile_h, gap, groups = 176, 99, 6, 4
        label = _font(12)
        chosen = removed_idx[:groups]
        width = groups * 3 * (tile_w + gap) + gap + (groups - 1) * 12
        strip = Image.new("RGB", (width, tile_h + 52), (255, 255, 255))
        d = ImageDraw.Draw(strip)
        x = gap
        for i in chosen:
            with Image.open(full[i - 1]) as a, Image.open(full[i]) as b:
                a = a.convert("RGB")
                b = b.convert("RGB")
                diff = ImageChops.difference(a, b).point(lambda v: min(255, v * 12))
                for k, (im, txt) in enumerate(((a, f"frame {i}"), (b, f"frame {i + 1}: removed"),
                                                (diff, "difference x12"))):
                    strip.paste(im.resize((tile_w, tile_h), Image.LANCZOS), (x, 28))
                    colour = (220, 38, 38) if k == 1 else (75, 85, 99)
                    d.text((x, 28 + tile_h + 4), txt, fill=colour, font=label)
                    if k == 1:
                        d.rectangle([x - 2, 26, x + tile_w + 1, 28 + tile_h + 1], outline=colour, width=3)
                    x += tile_w + gap
            x += 12
        d.text((gap, 6), f"{clip.name}: removed frame, its predecessor and the difference",
               fill=(17, 24, 39), font=_font(15))
        (ROOT / "assets").mkdir(exist_ok=True)
        strip.save(ROOT / "assets" / f"removed-{stem}.png", optimize=True)

        # side-by-side frames
        orig = _decode(clip, td / "orig", scale=True)
        clean = _decode(cleaned, td / "clean", scale=True)
        big = _font(20)
        total = len(orig)
        for n, f in enumerate(orig):
            canvas = Image.new("RGB", (PANEL_W * 2, PANEL_H + 34), (15, 23, 42))
            dd = ImageDraw.Draw(canvas)
            with Image.open(f) as im:
                left = im.convert("RGB")
            gone = n in set(removed_idx)
            canvas.paste(left, (0, 34))
            if gone:
                dd.rectangle([0, 34, PANEL_W - 1, 34 + PANEL_H - 1], outline=(220, 38, 38), width=8)
            dd.text((10, 6), f"original: {total} frames" + ("   REMOVED" if gone else ""),
                    fill=(248, 113, 113) if gone else (226, 232, 240), font=big)
            if n < len(clean):
                with Image.open(clean[n]) as im:
                    canvas.paste(im.convert("RGB"), (PANEL_W, 34))
            else:
                dd.text((PANEL_W + PANEL_W // 2 - 60, 34 + PANEL_H // 2), "(ended)",
                       fill=(148, 163, 184), font=big)
            dd.text((PANEL_W + 10, 6), f"cleaned: {len(clean)} frames", fill=(147, 197, 253), font=big)
            canvas.save(td / "out" / f"s_{n + 1:06d}.png")

        mp4 = ROOT / "examples" / f"compare-{stem}.mp4"
        subprocess.run(
            [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-y", "-framerate", fps,
             "-i", str(td / "out" / "s_%06d.png"), "-c:v", "libx264", "-preset", "slow", "-crf", "26",
             "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-map_metadata", "-1",
             "-fflags", "+bitexact", "-flags:v", "+bitexact", str(mp4)],
            check=True,
        )
        gif = ROOT / "assets" / f"compare-{stem}.gif"
        graph = ("trim=duration=2.5,setpts=PTS-STARTPTS,scale=480:-2,fps=12,split[s0][s1];"
                 "[s0]palettegen=max_colors=48[p];[s1][p]paletteuse=dither=bayer:bayer_scale=4")
        subprocess.run(
            [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-y", "-i", str(mp4), "-vf", graph,
             "-loop", "0", str(gif)],
            check=True,
        )
        print(f"{clip.name}: removed {len(removed_idx)} of {total}; "
              f"{mp4.name} {mp4.stat().st_size / 1e6:.2f} MB, {gif.name} {gif.stat().st_size / 1e6:.2f} MB")


def main(argv: list[str]) -> int:
    for a in argv:
        build(Path(a))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
