"""Generate the before/after visuals used in the README.

    python scripts/make_preview.py

Writes, for the example clips:
  assets/filmstrip-<clip>.png   first frames of the clip; frames that DupliKay removes are
                                outlined in red, the row below shows what is kept
  assets/preview-ai_dup_small.gif  original (left) and cleaned (right), played at the same fps
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from duplikay.ffmpeg import find_binary
from duplikay.pipeline import DedupOptions, process_video
from duplikay.similarity import find_duplicates, sorted_frames

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
TILE_W, TILE_H, GAP, N_TILES = 176, 99, 6, 12


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def filmstrip(clip: Path, out: Path) -> None:
    opts = DedupOptions()
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(
            [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-i", str(clip), "-fps_mode", "passthrough",
             str(Path(td) / "f_%06d.png")],
            check=True,
        )
        frames = sorted_frames(td)
        dropped = set(
            find_duplicates(frames, hash_threshold=opts.hash_threshold,
                            ssim_threshold=opts.ssim_threshold, history=opts.history)
        )
        shown = frames[:N_TILES]
        tiles = []
        for f in shown:
            with Image.open(f) as im:
                tiles.append(im.convert("RGB").resize((TILE_W, TILE_H), Image.LANCZOS))
        kept_tiles = [t for t, f in zip(tiles, shown, strict=True) if f not in dropped]
    width = N_TILES * (TILE_W + GAP) + GAP
    top, label_h = 34, 22
    height = top + 2 * (TILE_H + label_h + GAP) + 28
    canvas = Image.new("RGB", (width, height), (255, 255, 255))
    d = ImageDraw.Draw(canvas)
    big, small = _font(15), _font(12)
    title = f"{clip.name}: first {len(shown)} frames, then what is kept"
    d.text((GAP, 8), title, fill=(17, 24, 39), font=big)
    for i, (t, f) in enumerate(zip(tiles, shown, strict=True)):
        x = GAP + i * (TILE_W + GAP)
        y = top
        canvas.paste(t, (x, y))
        gone = f in dropped
        if gone:
            d.rectangle([x - 2, y - 2, x + TILE_W + 1, y + TILE_H + 1], outline=(220, 38, 38), width=4)
        d.text((x, y + TILE_H + 4), f"{i + 1}" + ("  removed" if gone else ""),
               fill=(220, 38, 38) if gone else (75, 85, 99), font=small)
    y2 = top + TILE_H + label_h + GAP + 6
    for i, t in enumerate(kept_tiles):
        x = GAP + i * (TILE_W + GAP)
        canvas.paste(t, (x, y2))
        d.text((x, y2 + TILE_H + 4), f"kept {i + 1}", fill=(37, 99, 235), font=small)
    out.parent.mkdir(exist_ok=True)
    canvas.save(out, optimize=True)
    print(f"wrote {out.relative_to(ROOT)} ({len(dropped & set(shown))} of {len(shown)} shown frames removed)")


def side_by_side_gif(clip: Path, out: Path, seconds: float = 2.0, width: int = 256) -> None:
    ffmpeg = find_binary("ffmpeg")
    with tempfile.TemporaryDirectory() as td:
        cleaned = Path(td) / "cleaned.mp4"
        process_video(clip, cleaned)
        graph = (
            f"[0:v]trim=duration={seconds},setpts=PTS-STARTPTS,scale={width}:-2[a];"
            f"[1:v]trim=duration={seconds},setpts=PTS-STARTPTS,scale={width}:-2[b];"
            "[a][b]hstack=inputs=2,fps=24,split[s0][s1];"
            "[s0]palettegen=max_colors=64[p];[s1][p]paletteuse=dither=bayer:bayer_scale=4"
        )
        subprocess.run(
            [ffmpeg, "-v", "error", "-nostdin", "-y", "-i", str(clip), "-i", str(cleaned),
             "-filter_complex", graph, "-loop", "0", str(out)],
            check=True,
        )
    print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size / 1e6:.2f} MB)")


def main() -> None:
    filmstrip(ROOT / "examples" / "ai_dup_small.mp4", ASSETS / "filmstrip-ai_dup_small.png")
    filmstrip(ROOT / "examples" / "testsrc_2s_720p30.mp4", ASSETS / "filmstrip-testsrc_2s_720p30.png")
    side_by_side_gif(ROOT / "examples" / "ai_dup_small.mp4", ASSETS / "preview-ai_dup_small.gif")


if __name__ == "__main__":
    main()
