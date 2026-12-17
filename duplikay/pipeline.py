"""End-to-end pipeline: decode, find duplicates, drop or fill them, re-encode at the source frame rate."""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from .analysis import RETIME_MIN_CONFIDENCE, find_stutter
from .ffmpeg import FFmpegError, find_binary, run
from .fill import FILL_MODES, cut_guarded_slots, fill_frames
from .probe import probe
from .similarity import DEFAULT_CUT_THRESHOLD, scan_frames, sorted_frames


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
    frame in each removed slot; retime removes duplicates and redistributes
    the kept frames evenly per scene when a confident periodic stutter
    pattern (>= 0.8) is detected (falling back to interpolate otherwise).
    interpolate, blend and retime keep the input frame count, frame rate,
    duration and audio."""
    scene_cuts: bool = True
    """Detect hard scene cuts and never interpolate, blend or retime across them."""
    cut_threshold: float = DEFAULT_CUT_THRESHOLD
    """Greyscale histogram distance (0..1) to the previous frame that marks a cut."""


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
    scene_cuts: int = 0
    """Number of hard cuts found (interpolate, blend and retime)."""
    slots_at_cuts: int = 0
    """Filled slots next to a cut that repeat a real frame instead of mixing two scenes."""
    audio: str = "none"
    """none (no audio in the input), copied, reencoded (copy was not possible in MP4)
    or dropped (remove mode, the output is shorter than the soundtrack)."""
    effective_mode: str = ""
    """Mode that actually ran; differs from *mode* when retime falls back to interpolate."""
    retimed: bool = False
    """True when retime redistributed the kept frames evenly per scene."""
    stutter_confidence: float | None = None
    """Detected periodic stutter confidence (0..1) evaluated for retime, or None."""
    fallback_reason: str | None = None
    """Explanation when retime fell back to interpolate; None otherwise."""

    def __post_init__(self) -> None:
        if not self.effective_mode:
            self.effective_mode = self.mode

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


def _mux_audio(video: Path, src: Path, out: Path) -> str:
    """Put the rendered *video* and every audio stream of *src* into *out*.

    The audio is copied bit for bit. Only if the MP4 container cannot hold the source
    codec (for example PCM or Vorbis) is it re-encoded to AAC. Both streams start at
    zero and the video keeps the input frame count and rate, so they stay in sync.
    """
    base = [
        find_binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-i", str(video), "-i", str(src),
        "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy",
    ]
    tail = ["-movflags", "+faststart", str(out)]
    try:
        run([*base, "-c:a", "copy", *tail])
        return "copied"
    except FFmpegError:
        run([*base, "-c:a", "aac", "-b:a", "192k", *tail])
        return "reencoded"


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
    frames; audio is not carried over because it would no longer line up.
    With mode="interpolate" or mode="blend" each removed frame is replaced
    in its slot, so the output has the same frame count, frame rate and
    duration as the input, and the input's audio is copied without
    re-encoding. With mode="retime", when a confident periodic stutter
    pattern (>= 0.8) is detected, each scene's kept frames are redistributed
    evenly across that scene's original frame count; otherwise it falls back
    explicitly to mode="interpolate".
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
        # Length-preserving modes need every input frame so frame indices and counts match.
        # mpdecimate would drop frames before they could be placed, so it is skipped.
        _extract_frames(src, frames_dir, opts.mpdecimate and not fill)
        frames = sorted_frames(frames_dir, ("f_*.png",))
        if not frames:
            raise RuntimeError(f"No frames could be decoded from {src.name}")
        after_mpdecimate = len(frames)

        scan = scan_frames(
            frames,
            hash_threshold=opts.hash_threshold,
            ssim_threshold=opts.ssim_threshold,
            history=opts.history,
            cut_threshold=opts.cut_threshold if (fill and opts.scene_cuts) else 2.0,
        )
        dropped = {frames[i] for i in scan.dropped}
        kept = [f for f in frames if f not in dropped]
        fps = f"{info.fps.numerator}/{info.fps.denominator}"
        audio = "dropped" if info.has_audio else "none"
        guarded: list[int] = []
        effective_mode = opts.mode
        retimed = False
        stutter_confidence: float | None = None
        fallback_reason: str | None = None

        if opts.mode == "retime":
            stutter = find_stutter(scan.dropped, len(frames))
            stutter_confidence = stutter.confidence if stutter is not None else None
            if not scan.dropped:
                effective_mode = "interpolate"
                fallback_reason = "no duplicates detected"
            elif stutter is None:
                effective_mode = "interpolate"
                fallback_reason = "no periodic stutter pattern detected"
            elif stutter.confidence < RETIME_MIN_CONFIDENCE:
                effective_mode = "interpolate"
                fallback_reason = (
                    f"stutter pattern confidence {stutter.confidence:.2f} "
                    f"below {RETIME_MIN_CONFIDENCE:.2f}"
                )
            else:
                retimed = True

        if fill:
            out_dir = work / "out"
            fill_frames(frames, dropped, effective_mode, out_dir, work, cuts=scan.cuts)
            if effective_mode in ("interpolate", "blend"):
                guarded = cut_guarded_slots([f not in dropped for f in frames], scan.cuts)
            frames_out = len(list(out_dir.glob("o_*.png")))
            if info.has_audio:
                video = work / "video.mp4"
                _encode(out_dir, "o_%06d.png", fps, video, opts)
                audio = _mux_audio(video, src, out)
            else:
                _encode(out_dir, "o_%06d.png", fps, out, opts)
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
            scene_cuts=len(scan.cuts),
            slots_at_cuts=len(guarded),
            audio=audio,
            effective_mode=effective_mode,
            retimed=retimed,
            stutter_confidence=stutter_confidence,
            fallback_reason=fallback_reason,
        )
    finally:
        if not keep_workdir:
            if own_tmp:
                shutil.rmtree(work, ignore_errors=True)
            else:
                shutil.rmtree(frames_dir, ignore_errors=True)
