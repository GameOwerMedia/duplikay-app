"""End-to-end pipeline: decode, find duplicates, drop or fill them, re-encode at the source frame rate."""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from .ffmpeg import find_binary, run
from .fill import FILL_MODES, fill_frames
from .probe import probe
from .similarity import find_duplicates, sorted_frames


@dataclass
class DedupOptions:
    """Tuning knobs. The defaults are conservative: they remove repeated and
    frozen frames but keep slow, genuine motion."""

    mpdecimate: bool = True
    """Run ffmpeg's mpdecimate filter while decoding (drops exact repeats cheaply)."""
    hash_threshold: int = 6
    """Maximum pHash Hamming distance for a frame pair to be checked with SSIM."""
    ssim_threshold: float = 0.99
    """Minimum SSIM for a frame pair to count as a duplicate."""
    history: int = 2
    """How many previously kept frames each frame is compared with."""
    crf: int = 18
    """x264 quality of the output (lower is better, 18 is visually lossless)."""
    preset: str = "medium"
    """x264 speed preset."""
    mode: str = "remove"
    """What to do with duplicate frames: remove drops them (the output gets
    shorter); interpolate and blend put a motion-interpolated or blended
    frame in each removed slot, so the output keeps the input frame count,
    frame rate and duration."""


@dataclass
class DedupResult:
    input_path: str
    output_path: str
    fps: float
    frames_in: int
    frames_after_mpdecimate: int
    frames_out: int
    duration_in: float
    duration_out: float
    mode: str = "remove"
    frames_filled: int = 0

    @property
    def frames_removed(self) -> int:
        return self.frames_in - self.frames_out

    @property
    def reduction_percent(self) -> float:
        return 100.0 * self.frames_removed / self.frames_in if self.frames_in else 0.0

    def to_dict(self) -> dict:
        data = asdict(self)
        data["frames_removed"] = self.frames_removed
        data["reduction_percent"] = round(self.reduction_percent, 2)
        return data


def default_output_path(src: Path) -> Path:
    return src.with_name(f"{src.stem}_dedup.mp4")


def _extract_frames(src: Path, dst: Path, use_mpdecimate: bool) -> None:
    cmd = [find_binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(src)]
    if use_mpdecimate:
        cmd += ["-vf", "mpdecimate"]
    cmd += ["-an", "-fps_mode", "passthrough", str(dst / "f_%06d.png")]
    run(cmd)


def _encode(frames_dir: Path, pattern: str, fps: str, out: Path, opts: DedupOptions) -> None:
    run(
        [
            find_binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-framerate", fps,
            "-i", str(frames_dir / pattern),
            # libx264 with yuv420p needs even dimensions
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
            "-c:v", "libx264", "-preset", opts.preset, "-crf", str(opts.crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-r", fps,
            str(out),
        ]
    )


def process_video(
    input_path: str | Path,
    output_path: str | Path | None = None,
    options: DedupOptions | None = None,
    *,
    workdir: str | Path | None = None,
    keep_workdir: bool = False,
    overwrite: bool = False,
) -> DedupResult:
    """Remove duplicate frames from *input_path* and write an H.264 MP4.

    With the default mode="remove" the output keeps the source frame rate
    and resolution, so it is shorter than the input by exactly the removed
    frames. With mode="interpolate" or mode="blend" each removed frame
    is replaced in its slot, so the output has the same frame count, frame rate
    and duration as the input. Audio is not carried over.
    """
    opts = options or DedupOptions()
    src = Path(input_path).resolve()
    info = probe(src)
    out = Path(output_path).resolve() if output_path else default_output_path(src)
    if out == src:
        raise ValueError("Output path must differ from the input path")
    if out.exists() and not overwrite:
        raise FileExistsError(f"{out} already exists (use overwrite=True / --overwrite)")
    out.parent.mkdir(parents=True, exist_ok=True)

    own_tmp = workdir is None
    work = Path(tempfile.mkdtemp(prefix="duplikay_")) if own_tmp else Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    frames_dir = work / "frames"
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir()
    try:
        if opts.mode not in FILL_MODES:
            raise ValueError(f"mode must be one of {', '.join(FILL_MODES)}")
        fill = opts.mode != "remove"
        # Fill modes need every input frame, because each removed frame keeps its slot.
        # mpdecimate would drop frames before they could be placed, so it is skipped.
        _extract_frames(src, frames_dir, opts.mpdecimate and not fill)
        frames = sorted_frames(frames_dir, ("f_*.png",))
        if not frames:
            raise RuntimeError(f"No frames could be decoded from {src.name}")
        after_mpdecimate = len(frames)

        dropped = set(
            find_duplicates(
                frames,
                hash_threshold=opts.hash_threshold,
                ssim_threshold=opts.ssim_threshold,
                history=opts.history,
            )
        )
        kept = [f for f in frames if f not in dropped]
        fps = f"{info.fps.numerator}/{info.fps.denominator}"
        if fill:
            out_dir = work / "out"
            fill_frames(frames, dropped, opts.mode, out_dir, work)
            _encode(out_dir, "o_%06d.png", fps, out, opts)
            frames_out = len(list(out_dir.glob("o_*.png")))
        else:
            for f in dropped:
                f.unlink()
            # Renumber kept frames into a gap-free sequence for the image2 demuxer.
            for i, f in enumerate(kept, start=1):
                f.rename(frames_dir / f"k_{i:06d}.png")
            _encode(frames_dir, "k_%06d.png", fps, out, opts)
            frames_out = len(kept)

        frames_in = info.frames or after_mpdecimate
        return DedupResult(
            input_path=str(src),
            output_path=str(out),
            fps=float(info.fps),
            frames_in=frames_in,
            frames_after_mpdecimate=after_mpdecimate,
            frames_out=frames_out,
            duration_in=round(info.duration, 3),
            duration_out=round(frames_out / float(info.fps), 3),
            mode=opts.mode,
            frames_filled=frames_out - len(kept) if fill else 0,
        )
    finally:
        if not keep_workdir:
            if own_tmp:
                shutil.rmtree(work, ignore_errors=True)
            else:
                shutil.rmtree(frames_dir, ignore_errors=True)
