"""Command-line interface: ``duplikay INPUT [-o OUTPUT] [options]``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .analysis import AnalysisReport, analyze
from .fill import FILL_MODES
from .pipeline import DedupOptions, process_video

MAX_LISTED = 24


def build_parser() -> argparse.ArgumentParser:
    d = DedupOptions()
    p = argparse.ArgumentParser(
        prog="duplikay",
        description="Remove duplicate and frozen frames from a video clip.",
    )
    p.add_argument("input", type=Path, help="input video (MP4, MOV, MKV, WebM, ...)")
    p.add_argument("-o", "--output", type=Path, help="output MP4 (default: <input>_dedup.mp4)")
    p.add_argument("--hash-threshold", type=int, default=d.hash_threshold,
                   help=f"max pHash Hamming distance to consider a pair (default {d.hash_threshold})")
    p.add_argument("--ssim-threshold", type=float, default=d.ssim_threshold,
                   help=f"min SSIM for a duplicate (default {d.ssim_threshold})")
    p.add_argument("--history", type=int, default=d.history,
                   help=f"compare with this many previously kept frames (default {d.history})")
    p.add_argument("--no-mpdecimate", action="store_true", help="skip ffmpeg's mpdecimate pre-pass")
    p.add_argument(
        "--mode", choices=FILL_MODES, default=d.mode,
        help="remove: drop duplicate frames, the output gets shorter (default); "
             "interpolate: replace each duplicate with a motion-interpolated frame; "
             "blend: replace each duplicate with a blend of its kept neighbours; "
             "retime: when a confident periodic stutter pattern (>= 0.8) is detected, "
             "redistribute the kept frames evenly per scene (falls back to interpolate otherwise). "
             "interpolate, blend and retime keep the input frame count, frame rate, duration and audio",
    )
    p.add_argument("--cut-threshold", type=float, default=d.cut_threshold,
                   help="greyscale histogram distance (0..1) to the previous frame that counts "
                        f"as a hard scene cut (default {d.cut_threshold})")
    p.add_argument("--no-scene-cuts", action="store_true",
                   help="do not detect scene cuts (interpolate, blend and retime may then mix two shots)")
    p.add_argument("--analyze-only", action="store_true",
                   help="only report duplicates, a periodic stutter pattern and scene cuts; "
                        "no video is written")
    p.add_argument("--crf", type=int, default=d.crf, help=f"x264 CRF of the output (default {d.crf})")
    p.add_argument("--preset", default=d.preset, help=f"x264 preset (default {d.preset})")
    p.add_argument("--workdir", type=Path, help="folder for intermediate frames (default: temp dir)")
    p.add_argument("--keep-workdir", action="store_true", help="keep intermediate frames")
    p.add_argument("-y", "--overwrite", action="store_true", help="overwrite the output file")
    p.add_argument("--json", action="store_true", help="print the result as JSON")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def _indices(values: list[int]) -> str:
    if not values:
        return "none"
    shown = ", ".join(str(v) for v in values[:MAX_LISTED])
    return shown + (f", ... ({len(values) - MAX_LISTED} more)" if len(values) > MAX_LISTED else "")


def _print_analysis(report: AnalysisReport) -> None:
    print(f"input       {report.input_path}")
    print(f"frames      {report.frames} at {report.fps:g} fps ({report.duration:.2f}s), "
          f"audio: {'yes' if report.has_audio else 'no'}")
    print(f"duplicates  {report.duplicate_count} ({report.duplicate_percent:.1f}%), "
          f"0-based: {_indices(report.duplicates)}")
    if report.stutter:
        s = report.stutter
        print(f"stutter     {s.description} (offset {', '.join(map(str, s.offsets))}, "
              f"confidence {s.confidence:.2f})")
    else:
        print("stutter     no periodic pattern")
    if report.cuts:
        print(f"cuts        {len(report.cuts)}, new scenes start at (0-based): {_indices(report.cuts)}")
    else:
        print("cuts        none")


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    opts = DedupOptions(
        mpdecimate=not args.no_mpdecimate,
        hash_threshold=args.hash_threshold,
        ssim_threshold=args.ssim_threshold,
        history=args.history,
        crf=args.crf,
        preset=args.preset,
        mode=args.mode,
        scene_cuts=not args.no_scene_cuts,
        cut_threshold=args.cut_threshold,
    )
    if args.analyze_only:
        try:
            report = analyze(args.input, opts, workdir=args.workdir)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"duplikay: error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(report.to_dict(), indent=2))
        else:
            _print_analysis(report)
        return 0

    try:
        result = process_video(
            args.input,
            args.output,
            opts,
            workdir=args.workdir,
            keep_workdir=args.keep_workdir,
            overwrite=args.overwrite,
        )
    except (OSError, ValueError, RuntimeError) as exc:  # FFmpeg errors are RuntimeErrors
        print(f"duplikay: error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(f"input   {result.input_path}")
        print(f"output  {result.output_path}")
        print(f"fps     {result.fps:g}")
        if result.mode == "remove":
            print(
                f"frames  {result.frames_in} -> {result.frames_out} "
                f"({result.frames_removed} removed, {result.reduction_percent:.1f}%)"
            )
        elif result.effective_mode == "retime":
            kept_count = result.frames_out - result.frames_filled
            conf = (
                f", stutter confidence {result.stutter_confidence:.2f}"
                if result.stutter_confidence is not None
                else ""
            )
            print(
                f"frames  {result.frames_in} -> {result.frames_out} "
                f"({kept_count} kept, retimed evenly{conf})"
            )
            if result.scene_cuts:
                print(f"cuts    {result.scene_cuts} scene cut(s) (each scene retimed separately)")
        else:
            print(
                f"frames  {result.frames_in} -> {result.frames_out} "
                f"({result.frames_filled} filled by {result.effective_mode})"
            )
            if result.fallback_reason:
                print(
                    f"note    {result.mode} fell back to {result.effective_mode} "
                    f"({result.fallback_reason})"
                )
            if result.scene_cuts:
                print(f"cuts    {result.scene_cuts} scene cut(s), {result.slots_at_cuts} slot(s) "
                      "next to a cut repeat a real frame")
        print(f"length  {result.duration_in:.2f}s -> {result.duration_out:.2f}s")
        print(f"audio   {result.audio}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
