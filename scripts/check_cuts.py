"""Check the cuts DupliKay makes on a clip.

    python scripts/check_cuts.py examples/fox_walk.mp4

For every frame, measures the share of pixels that change by more than 32 grey-levels
(any colour channel) against the previous frame. A clean result has a clear gap between the
removed frames (almost no change) and the kept ones (visible change). The output lists the
removed frame numbers, the largest change among removed frames, the smallest change among
kept frames, and any kept frames that are nearly static (possible missed repeats).
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from duplikay.ffmpeg import find_binary
from duplikay.pipeline import DedupOptions
from duplikay.similarity import find_duplicates, sorted_frames


def check(clip: Path) -> dict:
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
        change = {}
        prev = None
        for n, f in enumerate(frames, start=1):
            with Image.open(f) as im:
                cur = np.asarray(im.convert("RGB"), dtype=np.int16)
            if prev is not None:
                diff = np.abs(cur - prev).max(axis=2)
                change[n] = float((diff > 32).mean() * 100)
            prev = cur
    removed = [n for n, f in enumerate(frames, start=1) if f in dropped]
    kept = [n for n in change if n not in set(removed)]
    return {
        "frames": len(frames),
        "removed": removed,
        "max_changed_removed": max((change[n] for n in removed), default=0.0),
        "min_changed_kept": min((change[n] for n in kept), default=0.0),
        "static_kept": [n for n in kept if change[n] < 0.5],
        "change": change,
    }


def main(argv: list[str]) -> int:
    for arg in argv:
        r = check(Path(arg))
        print(f"{arg}: {r['frames']} frames, removed {len(r['removed'])}: {r['removed']}")
        print(f"  largest change among removed frames: {r['max_changed_removed']:.3f}% of pixels")
        print(f"  smallest change among kept frames:   {r['min_changed_kept']:.3f}% of pixels")
        print(f"  kept frames that are nearly static (<0.5% changed): {r['static_kept']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
