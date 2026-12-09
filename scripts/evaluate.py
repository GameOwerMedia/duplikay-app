"""Evaluate DupliKay on a set of clips and write a Markdown table.

    python scripts/evaluate.py examples/*.mp4

For every clip: frames before and after, frames removed, wall-clock time of the
default pipeline, and the frame numbers that were removed (decoded order,
without the mpdecimate pre-pass, so they refer to the original frames).
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

from duplikay.ffmpeg import find_binary
from duplikay.pipeline import DedupOptions, process_video
from duplikay.similarity import find_duplicates, sorted_frames


def dropped_indices(clip: Path, opts: DedupOptions) -> list[int]:
    """1-based numbers of the frames of *clip* that the similarity pass removes."""
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(
            [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-i", str(clip), "-fps_mode", "passthrough",
             str(Path(td) / "f_%06d.png")],
            check=True,
        )
        frames = sorted_frames(td)
        index = {f: i for i, f in enumerate(frames, start=1)}
        drops = find_duplicates(frames, hash_threshold=opts.hash_threshold,
                                ssim_threshold=opts.ssim_threshold, history=opts.history)
        return [index[f] for f in drops]


def main(argv: list[str]) -> int:
    opts = DedupOptions()
    print("| Clip | Size | Frames in | Frames out | Removed | Time |")
    print("|---|---|---|---|---|---|")
    for arg in argv:
        clip = Path(arg)
        with tempfile.TemporaryDirectory() as td:
            t0 = time.perf_counter()
            res = process_video(clip, Path(td) / "out.mp4", opts)
            dt = time.perf_counter() - t0
        drops = dropped_indices(clip, opts)
        size = clip.stat().st_size / 1e6
        print(f"| {clip.name} | {size:.1f} MB | {res.frames_in} | {res.frames_out} | "
              f"{res.frames_removed} ({res.reduction_percent:.1f}%) | {dt:.1f} s |")
        print(f"<!-- {clip.name} removed frames (no mpdecimate): {drops} -->", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
