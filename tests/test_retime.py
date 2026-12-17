"""Tests for --mode retime: periodic cadence retiming, scene cuts, audio and fallback."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

from duplikay import DedupOptions, probe, process_video
from duplikay.cli import main as cli_main
from duplikay.fill import _scene_ranges, retime_frames

from .conftest import EXAMPLE_CLIP, SCENE_B, requires_ffmpeg, write_clip

CAR_CLIP = EXAMPLE_CLIP.parent / "car_turn.mp4"


def _packet_pts(path: Path) -> list[float]:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "packet=pts_time", "-of", "json", str(path),
        ],
        text=True,
    )
    packets = json.loads(out).get("packets") or []
    return sorted(float(p["pts_time"]) for p in packets if "pts_time" in p)


def _audio_stream(path: Path) -> dict | None:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=codec_name,duration", "-of", "json", str(path),
        ],
        text=True,
    )
    streams = json.loads(out).get("streams") or []
    return streams[0] if streams else None


def _decode_frames(path: Path, dst: Path) -> list[np.ndarray]:
    dst.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(path), "-an", "-fps_mode", "passthrough", str(dst / "f_%06d.png"),
        ],
        check=True,
    )
    return [np.asarray(Image.open(p).convert("RGB"), dtype=np.float32) for p in sorted(dst.glob("f_*.png"))]


def _periodic_pattern(cycles: int, offset: int = 0) -> list[int]:
    """Every 4th frame repeats the frame before it: [0, 0, 1, 2, 3, 3, 4, 5, ...]."""
    pat: list[int] = []
    state = offset
    for _ in range(cycles):
        pat.extend([state, state, state + 1, state + 2])
        state += 3
    return pat


def test_scene_ranges_helper():
    assert _scene_ranges(10, []) == [(0, 10)]
    assert _scene_ranges(10, [4]) == [(0, 4), (4, 10)]
    assert _scene_ranges(10, [0, 4, 7, 10, 4]) == [(0, 4), (4, 7), (7, 10)]


def test_retime_frames_edge_cases(tmp_path: Path):
    """Single-kept-frame scenes and duplicate-free scenes keep exact frame counts."""
    frames: list[Path] = []
    for i in range(6):
        p = tmp_path / f"f_{i + 1:06d}.png"
        color = (20, 20, 20) if i < 3 else (220, 220, 220)
        Image.new("RGB", (32, 32), color).save(p)
        frames.append(p)
    # Scene 0 (0..3): only frame 0 kept; Scene 1 (3..6): all 3 frames kept.
    dropped = {frames[1], frames[2]}
    out = retime_frames(frames, dropped, tmp_path / "out", tmp_path / "work", cuts=[3])
    assert len(out) == 6
    for i in range(3):
        assert np.asarray(Image.open(out[i])).mean() < 30
    for i in range(3, 6):
        assert np.asarray(Image.open(out[i])).mean() > 200


@requires_ffmpeg
def test_retime_synthetic_periodic_preserves_length_and_cadence(tmp_path: Path):
    # 40 frames at 24 fps, 1 duplicate every 4 frames -> 30 unique, 10 duplicates (confidence 1.0)
    src = write_clip(tmp_path / "stutter.mp4", _periodic_pattern(10), fps=24)
    out = tmp_path / "retimed.mp4"
    res = process_video(src, out, DedupOptions(mode="retime"))

    assert res.mode == "retime"
    assert res.effective_mode == "retime"
    assert res.retimed is True
    assert res.fallback_reason is None
    assert res.stutter_confidence is not None and res.stutter_confidence >= 0.8
    assert res.frames_in == 40
    assert res.frames_out == 40
    assert res.frames_filled == 10

    info_in = probe(src)
    info_out = probe(out)
    assert info_out.frames == info_in.frames == 40
    assert info_out.fps == info_in.fps
    assert abs(info_out.duration - info_in.duration) < 0.05

    # Check monotonic, uniform PTS spacing at 1/24 s
    pts = _packet_pts(out)
    assert len(pts) == 40
    diffs = np.diff(pts)
    expected_step = 1.0 / float(info_in.fps)
    assert np.all(diffs > 0)
    assert np.allclose(diffs, expected_step, atol=1e-3)

    # Check that duplicate freeze-frames are gone (min neighbour diff is higher than original repeats)
    src_frames = _decode_frames(src, tmp_path / "dec_src")
    out_frames = _decode_frames(out, tmp_path / "dec_out")
    assert len(out_frames) == 40
    dup_indices = [1, 5, 9, 13, 17, 21, 25, 29, 33, 37]
    orig_dup_diffs = [float(np.abs(src_frames[i] - src_frames[i - 1]).mean()) for i in dup_indices]
    retime_diffs = [float(np.abs(out_frames[i] - out_frames[i - 1]).mean()) for i in range(1, 40)]
    assert min(retime_diffs) > max(orig_dup_diffs)


@requires_ffmpeg
def test_retime_example_ai_dup_small(tmp_path: Path):
    out = tmp_path / "ai_retimed.mp4"
    res = process_video(EXAMPLE_CLIP, out, DedupOptions(mode="retime"))

    assert res.mode == "retime"
    assert res.effective_mode == "retime"
    assert res.retimed is True
    assert res.fallback_reason is None
    assert res.stutter_confidence == 1.0
    assert res.frames_in == 129
    assert res.frames_out == 129
    assert res.frames_filled == 32

    info_in = probe(EXAMPLE_CLIP)
    info_out = probe(out)
    assert info_out.frames == 129
    assert info_out.fps == info_in.fps
    assert abs(info_out.duration - info_in.duration) < 0.05

    pts = _packet_pts(out)
    assert len(pts) == 129
    diffs = np.diff(pts)
    assert np.allclose(diffs, 1.0 / float(info_in.fps), atol=1e-3)


@requires_ffmpeg
def test_retime_respects_scene_cuts(tmp_path: Path):
    # Scene A: 20 frames (5 cycles of 4), Scene B: 20 frames (5 cycles of 4), hard cut at index 20.
    pattern = _periodic_pattern(5, offset=0) + _periodic_pattern(5, offset=SCENE_B)
    src = write_clip(tmp_path / "cut_stutter.mp4", pattern, fps=24)
    out = tmp_path / "cut_retimed.mp4"
    res = process_video(src, out, DedupOptions(mode="retime"))

    assert res.retimed is True
    assert res.effective_mode == "retime"
    assert res.scene_cuts == 1
    assert res.frames_in == 40
    assert res.frames_out == 40
    assert probe(out).frames == 40

    # Scene A is dark (mean ~30-50), Scene B is bright (mean ~200-220).
    # No frame should mix the two scenes across the cut at index 20.
    out_frames = _decode_frames(out, tmp_path / "dec_cut")
    assert len(out_frames) == 40
    scene_a_means = [float(f.mean()) for f in out_frames[:20]]
    scene_b_means = [float(f.mean()) for f in out_frames[20:]]
    assert max(scene_a_means) < 80.0
    assert min(scene_b_means) > 160.0


@requires_ffmpeg
def test_retime_preserves_audio(tmp_path: Path):
    src = write_clip(tmp_path / "stutter_audio.mp4", _periodic_pattern(8), fps=24, audio=True)
    out = tmp_path / "retimed_audio.mp4"
    res = process_video(src, out, DedupOptions(mode="retime"))

    assert res.retimed is True
    assert res.audio == "copied"
    assert res.frames_in == 32
    assert res.frames_out == 32

    info_out = probe(out)
    assert info_out.has_audio is True
    audio = _audio_stream(out)
    assert audio is not None
    assert audio["codec_name"] == "aac"
    assert abs(float(audio["duration"]) - info_out.duration) < 0.1


@requires_ffmpeg
def test_retime_fallback_on_irregular_duplicates_and_car_turn(tmp_path: Path):
    # Irregular duplicates (only 2 scattered repeats -> no periodic pattern)
    irregular = [*range(5), 4, *range(5, 15), 14, *range(15, 22)]
    src = write_clip(tmp_path / "irregular.mp4", irregular, fps=24)
    out = tmp_path / "irregular_out.mp4"
    res = process_video(src, out, DedupOptions(mode="retime"))

    assert res.mode == "retime"
    assert res.effective_mode == "interpolate"
    assert res.retimed is False
    assert res.fallback_reason is not None
    assert res.frames_in == len(irregular)
    assert res.frames_out == len(irregular)
    assert probe(out).frames == len(irregular)

    # Real example clip without periodic stutter pattern: car_turn.mp4
    out_car = tmp_path / "car_retime_fallback.mp4"
    res_car = process_video(CAR_CLIP, out_car, DedupOptions(mode="retime"))
    assert res_car.mode == "retime"
    assert res_car.effective_mode == "interpolate"
    assert res_car.retimed is False
    assert res_car.fallback_reason is not None
    assert res_car.frames_in == 129
    assert res_car.frames_out == 129


@requires_ffmpeg
def test_retime_cli_json_and_text(tmp_path: Path, capsys):
    # Periodic clip -> retimed
    periodic = write_clip(tmp_path / "cli_stutter.mp4", _periodic_pattern(6), fps=24)
    out1 = tmp_path / "cli_out1.mp4"
    rc = cli_main([str(periodic), "-o", str(out1), "--mode", "retime", "--json"])
    assert rc == 0
    data1 = json.loads(capsys.readouterr().out)
    assert data1["mode"] == "retime"
    assert data1["effective_mode"] == "retime"
    assert data1["retimed"] is True
    assert data1["fallback_reason"] is None
    assert data1["frames_in"] == 24 and data1["frames_out"] == 24

    # Clean clip (no duplicates) -> explicit fallback in JSON and text
    clean = write_clip(tmp_path / "cli_clean.mp4", list(range(16)), fps=24)
    out2 = tmp_path / "cli_out2.mp4"
    rc2 = cli_main([str(clean), "-o", str(out2), "--mode", "retime", "--json"])
    assert rc2 == 0
    data2 = json.loads(capsys.readouterr().out)
    assert data2["mode"] == "retime"
    assert data2["effective_mode"] == "interpolate"
    assert data2["retimed"] is False
    assert data2["fallback_reason"] == "no duplicates detected"
    assert data2["frames_in"] == 16 and data2["frames_out"] == 16

    out3 = tmp_path / "cli_out3.mp4"
    rc3 = cli_main([str(clean), "-o", str(out3), "--mode", "retime"])
    assert rc3 == 0
    text_out = capsys.readouterr().out
    assert "fell back to interpolate" in text_out


@requires_ffmpeg
def test_retime_fallback_on_low_confidence(tmp_path: Path):
    """A partial periodic pattern (confidence 0.70, between 0.6 and 0.8) falls back explicitly."""
    # 10 cycles of 4 frames; only 7 of the 10 cycles repeat frame 0 -> confidence = 7 / 10 = 0.70
    pattern: list[int] = []
    state = 0
    for c in range(10):
        if c < 7:
            pattern.extend([state, state, state + 1, state + 2])
            state += 3
        else:
            pattern.extend([state, state + 1, state + 2, state + 3])
            state += 4
    src = write_clip(tmp_path / "low_conf.mp4", pattern, fps=24)
    out = tmp_path / "low_conf_out.mp4"
    res = process_video(src, out, DedupOptions(mode="retime"))

    assert res.mode == "retime"
    assert res.effective_mode == "interpolate"
    assert res.retimed is False
    assert res.stutter_confidence is not None
    assert 0.6 <= res.stutter_confidence < 0.8
    assert res.fallback_reason is not None and "below 0.80" in res.fallback_reason
    assert res.frames_in == 40
    assert res.frames_out == 40
    assert probe(out).frames == 40
