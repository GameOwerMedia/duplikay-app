"""Regenerate assets/example-ssim.svg from examples/ai_dup_small.mp4.

    python scripts/make_figure.py

Plots, for every frame of the example clip, the SSIM against the previous
frame and marks the frames DupliKay drops with the default settings.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from duplikay.ffmpeg import find_binary
from duplikay.pipeline import DedupOptions
from duplikay.similarity import _load, find_duplicates, sorted_frames, ssim

ROOT = Path(__file__).resolve().parent.parent
CLIP = ROOT / "examples" / "ai_dup_small.mp4"
OUT = ROOT / "assets" / "example-ssim.svg"


def main() -> None:
    opts = DedupOptions()
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(
            [find_binary("ffmpeg"), "-v", "error", "-i", str(CLIP), "-fps_mode", "passthrough",
             str(Path(td) / "f_%06d.png")],
            check=True,
        )
        frames = sorted_frames(td)
        loaded = [_load(f) for f in frames]
        scores = [1.0] + [ssim(loaded[i].grey, loaded[i - 1].grey) for i in range(1, len(loaded))]
        dropped = set(
            find_duplicates(frames, hash_threshold=opts.hash_threshold,
                            ssim_threshold=opts.ssim_threshold, history=opts.history)
        )
        flags = [f in dropped for f in frames]

    n = len(scores)
    w, h, left, top, plot_h = 900, 300, 60, 30, 200
    bw = (w - left - 20) / n
    lo = 0.5

    def y(v: float) -> float:
        return top + plot_h * (1 - (max(v, lo) - lo) / (1 - lo))

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        'font-family="Helvetica, Arial, sans-serif" font-size="12">',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
    ]
    for v in (0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
        parts.append(f'<line x1="{left}" x2="{w - 20}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#e5e7eb"/>')
        parts.append(
            f'<text x="{left - 8}" y="{y(v) + 4:.1f}" text-anchor="end" fill="#4b5563">{v:.1f}</text>'
        )
    thr = opts.ssim_threshold
    parts.append(
        f'<line x1="{left}" x2="{w - 20}" y1="{y(thr):.1f}" y2="{y(thr):.1f}" '
        'stroke="#111827" stroke-dasharray="4 3"/>'
    )
    for i, (s, d) in enumerate(zip(scores[1:], flags[1:], strict=True), start=1):
        x = left + i * bw
        color = "#dc2626" if d else "#2563eb"
        parts.append(
            f'<rect x="{x:.1f}" y="{y(s):.1f}" width="{max(bw - 1, 1):.1f}" '
            f'height="{top + plot_h - y(s):.1f}" fill="{color}"/>'
        )
    base = top + plot_h
    parts += [
        f'<text x="{left}" y="{base + 20}" fill="#4b5563">frame 1</text>',
        f'<text x="{w - 20}" y="{base + 20}" text-anchor="end" fill="#4b5563">frame {n}</text>',
        f'<text x="{left}" y="{top - 10}" fill="#111827">SSIM to previous frame '
        f'(axis clipped at {lo}); dashed line = threshold {thr}</text>',
        f'<rect x="{left}" y="{base + 34}" width="12" height="12" fill="#2563eb"/>',
        f'<text x="{left + 18}" y="{base + 44}" fill="#111827">kept ({flags.count(False)})</text>',
        f'<rect x="{left + 120}" y="{base + 34}" width="12" height="12" fill="#dc2626"/>',
        f'<text x="{left + 138}" y="{base + 44}" fill="#111827">dropped ({flags.count(True)})</text>',
        "</svg>",
    ]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(parts) + "\n", encoding="utf-8", newline="\n")
    moving = [s for s, d in zip(scores[1:], flags[1:], strict=True) if not d]
    repeats = [s for s, d in zip(scores[1:], flags[1:], strict=True) if d]
    print(f"wrote {OUT.relative_to(ROOT)}: {n} frames, {flags.count(True)} dropped")
    print(f"SSIM kept frames {min(moving):.3f}-{max(moving):.3f}, "
          f"dropped {min(repeats):.3f}-{max(repeats):.3f}")


if __name__ == "__main__":
    main()
