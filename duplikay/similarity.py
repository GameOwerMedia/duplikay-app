"""Near-duplicate detection on a sequence of still frames.

A frame is treated as a duplicate of a reference frame when **both** tests agree:

1. the Hamming distance between their perceptual hashes (pHash) is at most
   ``hash_threshold``, a cheap filter that rejects clearly different frames; and
2. their structural similarity (SSIM, computed on downscaled greyscale images)
   is at least ``ssim_threshold``, which confirms the match.

Each frame is compared with the last ``history`` *kept* frames, so short
A-B-A flicker patterns are caught as well as plain repeats.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity

SSIM_MAX_SIDE = 512


@dataclass
class _Frame:
    path: Path
    phash: imagehash.ImageHash
    grey: np.ndarray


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
    return _Frame(path=path, phash=phash, grey=arr)


def ssim(a: np.ndarray, b: np.ndarray) -> float:
    """SSIM of two equally sized greyscale uint8 images (1.0 = identical)."""
    if a.shape != b.shape:
        return 0.0
    if min(a.shape) < 7:
        return 1.0 if np.array_equal(a, b) else 0.0
    return float(structural_similarity(a, b, data_range=255))


def is_duplicate(a: _Frame, b: _Frame, hash_threshold: int, ssim_threshold: float) -> bool:
    if (a.phash - b.phash) > hash_threshold:
        return False
    return ssim(a.grey, b.grey) >= ssim_threshold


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
    if history < 1:
        raise ValueError("history must be at least 1")
    if not 0.0 < ssim_threshold <= 1.0:
        raise ValueError("ssim_threshold must be in (0, 1]")
    if hash_threshold < 0:
        raise ValueError("hash_threshold must be >= 0")

    kept: list[_Frame] = []
    dropped: list[Path] = []
    for raw in frames:
        cur = _load(Path(raw))
        if any(is_duplicate(ref, cur, hash_threshold, ssim_threshold) for ref in kept[-history:]):
            dropped.append(cur.path)
        else:
            kept.append(cur)
    return dropped


def sorted_frames(folder: str | Path, patterns: Sequence[str] = ("*.png",)) -> list[Path]:
    """Frame files in *folder*, sorted by name."""
    folder = Path(folder)
    files: list[Path] = []
    for pattern in patterns:
        files.extend(folder.glob(pattern))
    return sorted(files)
