"""Filling the slots of removed duplicate frames so the output keeps the input length.

Two fill methods are provided:

* blend: the slot is a linear cross-fade of the nearest kept frame before it and
  the nearest kept frame after it (Pillow Image.blend).
* interpolate: motion-compensated interpolation (ffmpeg minterpolate with
  mi_mode=mci) between those two kept frames.

Both work gap by gap: for a run of g removed frames between two kept frames, exactly
g replacement frames are produced, so the output has exactly as many frames as the
input. Removed frames after the last kept frame have no later neighbour and repeat the
last kept frame.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image

from .ffmpeg import FFmpegError, find_binary, run

FILL_MODES = ("remove", "interpolate", "blend")


def _gaps(keep: list[bool]) -> list[tuple[int, int]]:
    """Return (start, end) index pairs of consecutive removed frames; end is exclusive."""
    gaps = []
    i = 0
    n = len(keep)
    while i < n:
        if keep[i]:
            i += 1
            continue
        j = i
        while j < n and not keep[j]:
            j += 1
        gaps.append((i, j))
        i = j
    return gaps


def _blend(prev: Path, nxt: Path | None, count: int) -> list[Image.Image]:
    with Image.open(prev) as a:
        a = a.convert("RGB")
        if nxt is None:
            return [a.copy() for _ in range(count)]
        with Image.open(nxt) as b:
            b = b.convert("RGB")
            total = count + 1  # steps between prev and nxt
            return [Image.blend(a, b, (k + 1) / total) for k in range(count)]


def _interpolate(prev: Path, nxt: Path, count: int, work: Path) -> list[Image.Image]:
    """Ask ffmpeg for exactly *count* motion-interpolated frames between *prev* and *nxt*."""
    src = work / "pair"
    dst = work / "mi"
    for d in (src, dst):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    # Three input frames at 1 fps: prev, next, next (the clone gives minterpolate a frame
    # to interpolate towards). Asking for count+1 fps yields prev, count new frames, next.
    shutil.copyfile(prev, src / "p_000001.png")
    shutil.copyfile(nxt, src / "p_000002.png")
    shutil.copyfile(nxt, src / "p_000003.png")
    rate = count + 1
    run(
        [
            find_binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-framerate", "1", "-i", str(src / "p_%06d.png"),
            "-vf",
            f"minterpolate=fps={rate}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1:scd=none",
            "-fps_mode", "passthrough",
            str(dst / "m_%06d.png"),
        ]
    )
    made = sorted(dst.glob("m_*.png"))
    if len(made) != count + 2:
        raise FFmpegError(
            f"minterpolate produced {len(made)} frames, expected {count + 2}; "
            "use --mode blend instead"
        )
    images = []
    for p in made[1:-1]:
        with Image.open(p) as im:
            images.append(im.convert("RGB"))
    return images


def fill_frames(
    frames: list[Path], dropped: set[Path], mode: str, out_dir: Path, work: Path
) -> list[Path]:
    """Write the output frame sequence o_%06d.png into *out_dir* and return it.

    *frames* are all decoded input frames in order.
    """
    if mode not in FILL_MODES:
        raise ValueError(f"mode must be one of {', '.join(FILL_MODES)}")
    out_dir.mkdir(parents=True, exist_ok=True)
    keep = [f not in dropped for f in frames]
    written: list[Path] = []

    def put(img_or_path, index: int) -> None:
        dst = out_dir / f"o_{index:06d}.png"
        if isinstance(img_or_path, Path):
            shutil.copyfile(img_or_path, dst)
        else:
            img_or_path.save(dst)
        written.append(dst)

    if mode == "remove":
        for f, k in zip(frames, keep, strict=True):
            if k:
                put(f, len(written) + 1)
        return written

    for f, k in zip(frames, keep, strict=True):
        if k:
            put(f, len(written) + 1)
        else:
            written.append(None)  # type: ignore[arg-type]

    for start, end in _gaps(keep):
        count = end - start
        prev = frames[start - 1]  # the first frame is always kept
        nxt = frames[end] if end < len(frames) else None
        if nxt is None or mode == "blend":
            images = _blend(prev, nxt, count)
        else:
            images = _interpolate(prev, nxt, count, work)
        for k, img in enumerate(images):
            put(img, start + k + 1)
    return sorted(out_dir.glob("o_*.png"))
