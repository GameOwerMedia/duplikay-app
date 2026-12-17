"""Diagnosis without rendering: duplicates, a periodic stutter pattern and scene cuts.

``analyze(path)`` decodes every frame once (no mpdecimate pre-pass, so frame indices
match the input), runs the same duplicate test as the pipeline and the scene-cut test,
and looks for a regular cadence in the duplicate positions, such as the "one repeated
frame every 4 frames" pattern that some video generators produce.
"""

from __future__ import annotations

import shutil
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .ffmpeg import find_binary, run
from .probe import probe
from .similarity import scan_frames, sorted_frames

if TYPE_CHECKING:
    from .pipeline import DedupOptions

MAX_PERIOD = 64
MIN_CONFIDENCE = 0.6
RETIME_MIN_CONFIDENCE = 0.8


@dataclass
class StutterPattern:
    """Duplicates that repeat with a fixed period."""

    period: int
    """Length of one cycle in frames."""
    offsets: list[int]
    """0-based positions of the repeated frames inside a cycle (index mod period)."""
    confidence: float
    """Overlap (0..1) between the detected duplicates and the ideal periodic pattern."""
    description: str


@dataclass
class AnalysisReport:
    input_path: str
    fps: float
    frames: int
    duration: float
    width: int
    height: int
    has_audio: bool
    duplicates: list[int] = field(default_factory=list)
    """0-based indices of duplicate frames."""
    cuts: list[int] = field(default_factory=list)
    """0-based indices of frames that start a new scene."""
    stutter: StutterPattern | None = None
    settings: dict = field(default_factory=dict)

    @property
    def duplicate_count(self) -> int:
        return len(self.duplicates)

    @property
    def duplicate_percent(self) -> float:
        return 100.0 * len(self.duplicates) / self.frames if self.frames else 0.0

    def to_dict(self) -> dict:
        data = asdict(self)
        data["duplicate_count"] = self.duplicate_count
        data["duplicate_percent"] = round(self.duplicate_percent, 2)
        data["cut_count"] = len(self.cuts)
        data["frames_after_remove"] = self.frames - self.duplicate_count
        return data


def find_stutter(duplicates: list[int], frames: int, max_period: int = MAX_PERIOD) -> StutterPattern | None:
    """Look for a period p such that the duplicates sit at fixed positions inside each cycle.

    For every candidate period the residues (index mod p) that hold a duplicate in at
    least half of their cycles (and at least twice) are taken as the pattern. Periods
    up to a third of the clip are tried, so a pattern repeats at least three times. The
    confidence is the overlap (intersection over union) between the duplicates and that
    ideal pattern; the shortest period with the best confidence wins. Returns None when
    there are fewer than 4 duplicates or no pattern reaches a confidence of 0.6.
    """
    dups = sorted(set(duplicates))
    if len(dups) < 4 or frames < 6:
        return None
    best: tuple[float, int, list[int]] | None = None
    for p in range(2, min(max_period, frames // 3) + 1):
        counts = Counter(d % p for d in dups)
        offsets = sorted(
            r for r, c in counts.items() if c >= 2 and c >= 0.5 * len(range(r, frames, p))
        )
        if not offsets or len(offsets) > p // 2:
            continue
        hits = sum(counts[r] for r in offsets)
        ideal = sum(len(range(r, frames, p)) for r in offsets)
        if hits < 4:
            continue
        confidence = hits / (len(dups) + ideal - hits)
        if best is None or confidence > best[0] + 1e-9:
            best = (confidence, p, offsets)
    if best is None or best[0] < MIN_CONFIDENCE:
        return None
    confidence, period, offsets = best
    n = len(offsets)
    description = f"{n} repeated frame{'s' if n > 1 else ''} every {period} frames"
    return StutterPattern(period=period, offsets=offsets, confidence=round(confidence, 3),
                          description=description)


def analyze(
    input_path: str | Path,
    options: DedupOptions | None = None,
    *,
    workdir: str | Path | None = None,
) -> AnalysisReport:
    """Report duplicates, a periodic stutter pattern and scene cuts of a clip without rendering.

    Uses the duplicate thresholds and the cut threshold of *options*; the mode, the
    mpdecimate switch and the encoder settings are ignored.
    """
    if options is None:
        from .pipeline import DedupOptions

        opts = DedupOptions()
    else:
        opts = options
    src = Path(input_path).resolve()
    info = probe(src)
    own_tmp = workdir is None
    work = Path(tempfile.mkdtemp(prefix="duplikay_analyze_")) if own_tmp else Path(workdir)
    frames_dir = work / "analyze_frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True)
    try:
        run(
            [
                find_binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-i", str(src), "-an", "-fps_mode", "passthrough", str(frames_dir / "f_%06d.png"),
            ]
        )
        frames = sorted_frames(frames_dir, ("f_*.png",))
        if not frames:
            raise RuntimeError(f"No frames could be decoded from {src.name}")
        scan = scan_frames(
            frames,
            hash_threshold=opts.hash_threshold,
            ssim_threshold=opts.ssim_threshold,
            history=opts.history,
            cut_threshold=opts.cut_threshold if opts.scene_cuts else 2.0,
        )
    finally:
        if own_tmp:
            shutil.rmtree(work, ignore_errors=True)
        else:
            shutil.rmtree(frames_dir, ignore_errors=True)
    count = len(frames)
    return AnalysisReport(
        input_path=str(src),
        fps=float(info.fps),
        frames=count,
        duration=round(info.duration, 3),
        width=info.width,
        height=info.height,
        has_audio=info.has_audio,
        duplicates=scan.dropped,
        cuts=scan.cuts,
        stutter=find_stutter(scan.dropped, count),
        settings={
            "hash_threshold": opts.hash_threshold,
            "ssim_threshold": opts.ssim_threshold,
            "history": opts.history,
            "cut_threshold": opts.cut_threshold if opts.scene_cuts else None,
        },
    )
