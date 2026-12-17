"""Filling or retiming removed duplicate frames so the output keeps the input length.

Three length-preserving methods are provided:

* blend: each removed slot is a linear cross-fade of the nearest kept frame before
  it and the nearest kept frame after it (Pillow Image.blend).
* interpolate: motion-compensated interpolation (ffmpeg minterpolate with
  mi_mode=mci) gap by gap between those two kept frames.
* retime: removes duplicates within each scene and redistributes the kept frames
  evenly across that scene's original frame count using ffmpeg minterpolate
  (mi_mode=mci), smoothing out a periodic stutter cadence.

All three produce exactly as many frames as the input. In blend and interpolate,
removed frames after the last kept frame have no later neighbour and repeat the
last kept frame.

Scene cuts: in blend and interpolate, gaps that span a hard cut are never mixed;
each slot repeats the nearest real frame of its own scene. In retime, each scene
between hard cuts is retimed as its own segment, so frames are never interpolated
across a cut boundary.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterable
from fractions import Fraction
from pathlib import Path

from PIL import Image

from .ffmpeg import FFmpegError, find_binary, run

FILL_MODES = ("remove", "interpolate", "blend", "retime")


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


def _scene_ranges(n: int, cuts: Iterable[int]) -> list[tuple[int, int]]:
    """Return half-open (start, end) index ranges for each scene in a clip of *n* frames."""
    boundaries = sorted({c for c in cuts if 0 < c < n})
    points = [0, *boundaries, n]
    return [(points[i], points[i + 1]) for i in range(len(points) - 1)]


def scene_ids(n: int, cuts: Iterable[int]) -> list[int]:
    """Scene number of each of *n* frames; a cut index is the first frame of a new scene."""
    starts = {c for c in cuts if 0 < c < n}
    ids = []
    scene = 0
    for i in range(n):
        if i in starts:
            scene += 1
        ids.append(scene)
    return ids


def cut_guarded_slots(keep: list[bool], cuts: Iterable[int]) -> list[int]:
    """Indices of removed frames whose gap spans a scene cut (filled by repeating a frame)."""
    scene = scene_ids(len(keep), cuts)
    slots: list[int] = []
    for start, end in _gaps(keep):
        if start > 0 and end < len(keep) and scene[start - 1] != scene[end]:
            slots.extend(range(start, end))
    return slots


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


def _retime_segment(kept: list[Path], target_count: int, work: Path) -> list[Path]:
    """Redistribute *kept* frames evenly across *target_count* frames with minterpolate."""
    k = len(kept)
    if k == 0 or target_count <= 0:
        return []
    if k == target_count:
        return list(kept)
    if k == 1:
        return [kept[0]] * target_count

    src = work / "retime_src"
    dst = work / "retime_dst"
    for d in (src, dst):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)

    for idx, p in enumerate(kept, start=1):
        shutil.copyfile(p, src / f"r_{idx:06d}.png")
    # Clone the last kept frame so minterpolate has a lookahead frame and emits t = k - 1.
    shutil.copyfile(kept[-1], src / f"r_{k + 1:06d}.png")

    ratio = Fraction(target_count - 1, k - 1)
    fps_expr = f"{ratio.numerator}/{ratio.denominator}"
    run(
        [
            find_binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-framerate", "1", "-i", str(src / "r_%06d.png"),
            "-vf",
            f"minterpolate=fps={fps_expr}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1:scd=none",
            "-fps_mode", "passthrough",
            str(dst / "m_%06d.png"),
        ]
    )
    made = sorted(dst.glob("m_*.png"))
    if len(made) == target_count + 1:
        made = made[:target_count]
    elif len(made) == target_count - 1:
        made.append(kept[-1])
    elif len(made) != target_count:
        raise FFmpegError(
            f"minterpolate produced {len(made)} frames for segment, expected {target_count}; "
            "use --mode interpolate or --mode blend instead"
        )
    return made


def retime_frames(
    frames: list[Path],
    dropped: set[Path],
    out_dir: Path,
    work: Path,
    cuts: Iterable[int] = (),
) -> list[Path]:
    """Write an evenly retimed sequence o_%06d.png into *out_dir*, segmented at scene cuts.

    Each scene between hard cuts keeps its exact original frame count, so frames are
    never interpolated across a cut boundary and the total frame count is unchanged.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    keep = [f not in dropped for f in frames]
    out_idx = 1
    for seg_i, (start, end) in enumerate(_scene_ranges(len(frames), cuts)):
        target_count = end - start
        seg_frames = frames[start:end]
        seg_kept = [frames[i] for i in range(start, end) if keep[i]]
        seg_work = work / f"retime_seg_{seg_i:04d}"
        try:
            if not seg_kept or len(seg_kept) == target_count:
                produced = seg_frames
            elif len(seg_kept) == 1:
                produced = [seg_kept[0]] * target_count
            else:
                produced = _retime_segment(seg_kept, target_count, seg_work)
            for src_path in produced:
                shutil.copyfile(src_path, out_dir / f"o_{out_idx:06d}.png")
                out_idx += 1
        finally:
            shutil.rmtree(seg_work, ignore_errors=True)
    return sorted(out_dir.glob("o_*.png"))


def fill_frames(
    frames: list[Path],
    dropped: set[Path],
    mode: str,
    out_dir: Path,
    work: Path,
    cuts: Iterable[int] = (),
) -> list[Path]:
    """Write the output frame sequence o_%06d.png into *out_dir* and return it.

    *frames* are all decoded input frames in order. *cuts* are 0-based indices of
    frames that start a new scene; gaps across a cut are never interpolated or blended.
    """
    if mode not in FILL_MODES:
        raise ValueError(f"mode must be one of {', '.join(FILL_MODES)}")
    if mode == "retime":
        return retime_frames(frames, dropped, out_dir, work, cuts=cuts)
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

    scene = scene_ids(len(frames), cuts)
    for start, end in _gaps(keep):
        count = end - start
        prev = frames[start - 1]  # the first frame is always kept
        nxt = frames[end] if end < len(frames) else None
        if nxt is not None and scene[start - 1] != scene[end]:
            # A hard cut lies inside or right after the gap: repeat the nearest real frame
            # of each slot's own scene instead of mixing two shots.
            fillers: list = [prev if scene[k] == scene[start - 1] else nxt for k in range(start, end)]
        elif nxt is None or mode == "blend":
            fillers = _blend(prev, nxt, count)
        else:
            fillers = _interpolate(prev, nxt, count, work)
        for k, item in enumerate(fillers):
            put(item, start + k + 1)
    return sorted(out_dir.glob("o_*.png"))
