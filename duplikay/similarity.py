"""Near-duplicate and scene-cut detection on a sequence of still frames.

A frame is treated as a duplicate of a reference frame when **both** tests agree:

1. the Hamming distance between their perceptual hashes (pHash) is at most
   ``hash_threshold``, a cheap filter that rejects clearly different frames; and
2. their structural similarity (SSIM, computed on downscaled greyscale images)
   is at least ``ssim_threshold``, which confirms the match.

Each frame is compared with the last ``history`` *kept* frames, so short
A-B-A flicker patterns are caught as well as plain repeats.

A kept frame starts a new scene (a hard cut) when its greyscale histogram differs
strongly from the histogram of the frame decoded just before it (see
:func:`histogram_distance`). A duplicate is by definition almost identical to a recent
kept frame, so a frame is never reported as both a duplicate and a cut.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity

SSIM_MAX_SIDE = 512
HIST_BINS = 64
DEFAULT_CUT_THRESHOLD = 0.4


@dataclass
class _Frame:
    path: Path
    phash: imagehash.ImageHash
    grey: np.ndarray
    hist: np.ndarray


def _histogram(grey: np.ndarray) -> np.ndarray:
    counts = np.bincount((grey >> 2).ravel(), minlength=HIST_BINS).astype(np.float64)
    return counts / max(1, grey.size)


def _load(path: Path) -> _Frame:
    with Image.open(path) as img:
        img.load()
        phash = imagehash.phash(img)
        grey = img.convert("L")
        scale = SSIM_MAX_SIDE / max(grey.size)
        if scale < 1:
            grey = grey.resize(
                (max(7, round(grey.width * scale)), max(7, round(grey.height * scale))),
                Image.BILINEAR,
            )
        arr = np.asarray(grey, dtype=np.uint8)
    return _Frame(path=path, phash=phash, grey=arr, hist=_histogram(arr))


def ssim(a: np.ndarray, b: np.ndarray) -> float:
    """SSIM of two equally sized greyscale uint8 images (1.0 = identical)."""
    if a.shape != b.shape:
        return 0.0
    if min(a.shape) < 7:
        return 1.0 if np.array_equal(a, b) else 0.0
    return float(structural_similarity(a, b, data_range=255))


def histogram_distance(a: np.ndarray, b: np.ndarray) -> float:
    """Total variation distance of two normalised histograms: 0 = same, 1 = disjoint."""
    return float(0.5 * np.abs(a - b).sum())


def is_duplicate(a: _Frame, b: _Frame, hash_threshold: int, ssim_threshold: float) -> bool:
    if (a.phash - b.phash) > hash_threshold:
        return False
    return ssim(a.grey, b.grey) >= ssim_threshold


@dataclass
class ScanResult:
    """Outcome of :func:`scan_frames` for frames given in playback order."""

    frames: list[Path] = field(default_factory=list)
    dropped: list[int] = field(default_factory=list)
    """0-based indices of duplicate frames."""
    cuts: list[int] = field(default_factory=list)
    """0-based indices of frames that start a new scene (never 0)."""
    cut_scores: list[float] = field(default_factory=list)
    """Histogram distance of each frame to the frame before it (0.0 for the first)."""


def _check(hash_threshold: int, ssim_threshold: float, history: int, cut_threshold: float) -> None:
    if history < 1:
        raise ValueError("history must be at least 1")
    if not 0.0 < ssim_threshold <= 1.0:
        raise ValueError("ssim_threshold must be in (0, 1]")
    if hash_threshold < 0:
        raise ValueError("hash_threshold must be >= 0")
    if cut_threshold <= 0.0:
        raise ValueError("cut_threshold must be > 0 (a value above 1 disables cut detection)")


def scan_frames(
    frames: Iterable[str | Path],
    *,
    hash_threshold: int = 6,
    ssim_threshold: float = 0.99,
    history: int = 2,
    cut_threshold: float = DEFAULT_CUT_THRESHOLD,
) -> ScanResult:
    """Find duplicate frames and scene cuts in one pass (each frame is decoded once).

    The first frame is always kept. A kept frame whose histogram distance to the
    previous frame is at least *cut_threshold* starts a new scene. A frame that
    duplicates a recent kept frame is never a cut, and a cut is never a duplicate.
    """
    _check(hash_threshold, ssim_threshold, history, cut_threshold)
    result = ScanResult()
    kept: list[_Frame] = []
    prev: _Frame | None = None
    for i, raw in enumerate(frames):
        cur = _load(Path(raw))
        result.frames.append(cur.path)
        score = histogram_distance(prev.hist, cur.hist) if prev is not None else 0.0
        result.cut_scores.append(round(score, 4))
        if any(is_duplicate(ref, cur, hash_threshold, ssim_threshold) for ref in kept[-history:]):
            result.dropped.append(i)
        else:
            if prev is not None and score >= cut_threshold:
                result.cuts.append(i)
            kept.append(cur)
        prev = cur
    return result


def find_duplicates(
    frames: Iterable[str | Path],
    *,
    hash_threshold: int = 6,
    ssim_threshold: float = 0.99,
    history: int = 2,
) -> list[Path]:
    """Return the frames to drop, in order.

    *frames* must be in playback order. The first frame is always kept.
    """
    res = scan_frames(
        frames, hash_threshold=hash_threshold, ssim_threshold=ssim_threshold, history=history
    )
    return [res.frames[i] for i in res.dropped]


def sorted_frames(folder: str | Path, patterns: Sequence[str] = ("*.png",)) -> list[Path]:
    """Frame files in *folder*, sorted by name."""
    folder = Path(folder)
    files: list[Path] = []
    for pattern in patterns:
        files.extend(folder.glob(pattern))
    return sorted(files)
