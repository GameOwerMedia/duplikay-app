"""Scene-cut detection and the rule that interpolate and blend never mix two scenes."""

from __future__ import annotations

import subprocess

import numpy as np
import pytest
from PIL import Image

from duplikay import DedupOptions, analyze, process_video
from duplikay.fill import cut_guarded_slots, fill_frames, scene_ids
from duplikay.similarity import scan_frames, sorted_frames

from .conftest import CUT_PATTERN, SCENE_B, draw_frame, requires_ffmpeg

# Mean grey level: scene A is dark (about 35), scene B bright (about 215); a frame that
# mixes both lands in between.
DARK_MAX = 70
BRIGHT_MIN = 180


def _mean(img) -> float:
    return float(np.asarray(img.convert("L"), dtype=np.float32).mean())


def _decode(src, folder):
    folder.mkdir()
    subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(src), "-fps_mode", "passthrough",
         str(folder / "f_%06d.png")],
        check=True,
    )
    frames = []
    for p in sorted_frames(folder):
        with Image.open(p) as im:
            frames.append(im.convert("RGB"))
    return frames


def _pngs(tmp_path, states):
    paths = []
    for k, s in enumerate(states, start=1):
        p = tmp_path / f"f_{k:06d}.png"
        draw_frame(s).save(p)
        paths.append(p)
    return paths


def test_scan_finds_the_cut_and_the_duplicates_next_to_it(tmp_path):
    frames = _pngs(tmp_path, CUT_PATTERN)
    res = scan_frames(frames)
    assert res.dropped == [10, 12]
    assert res.cuts == [11]
    assert 11 not in res.dropped  # a cut is not a duplicate
    assert res.cut_scores[11] > 0.8
    assert max(s for i, s in enumerate(res.cut_scores) if i != 11) < 0.2


def test_cut_threshold_above_one_disables_cuts(tmp_path):
    res = scan_frames(_pngs(tmp_path, CUT_PATTERN), cut_threshold=1.01)
    assert res.cuts == []
    assert res.dropped == [10, 12]


def test_invalid_cut_threshold(tmp_path):
    with pytest.raises(ValueError):
        scan_frames(_pngs(tmp_path, [0, 1]), cut_threshold=0)


def test_scene_ids_and_guarded_slots():
    assert scene_ids(6, [3]) == [0, 0, 0, 1, 1, 1]
    keep = [True, True, False, True, False, True]
    assert cut_guarded_slots(keep, [3]) == [2]
    assert cut_guarded_slots(keep, []) == []


@pytest.mark.parametrize("mode", ["interpolate", "blend"])
def test_fill_repeats_the_real_frame_before_a_cut(tmp_path, mode):
    frames = _pngs(tmp_path, [0, 1, 1, SCENE_B, SCENE_B + 1])
    out = fill_frames(frames, {frames[2]}, mode, tmp_path / "out", tmp_path / "work", cuts=[3])
    assert len(out) == 5
    with Image.open(out[2]) as slot, Image.open(frames[1]) as real:
        assert np.array_equal(np.asarray(slot.convert("RGB")), np.asarray(real.convert("RGB")))


@requires_ffmpeg
@pytest.mark.parametrize("mode", ["interpolate", "blend"])
def test_fill_modes_never_mix_scenes_at_a_cut(cut_clip, tmp_path, mode):
    out = tmp_path / f"{mode}.mp4"
    res = process_video(cut_clip, out, DedupOptions(mode=mode))
    assert res.frames_out == len(CUT_PATTERN) == 21
    assert res.frames_filled == 2
    assert res.scene_cuts == 1
    assert res.slots_at_cuts == 1
    frames = _decode(out, tmp_path / "dec")
    assert len(frames) == 21
    means = [_mean(f) for f in frames]
    assert all(m < DARK_MAX for m in means[:11]), means
    assert all(m > BRIGHT_MIN for m in means[11:]), means
    # the slot right before the cut repeats the last real frame of scene A
    assert abs(means[10] - means[9]) < 2.0


@requires_ffmpeg
def test_without_cut_detection_blend_mixes_the_scenes(cut_clip, tmp_path):
    """Control: the guard is what keeps the scenes apart."""
    out = tmp_path / "nocuts.mp4"
    res = process_video(cut_clip, out, DedupOptions(mode="blend", scene_cuts=False))
    assert res.frames_out == 21
    assert res.scene_cuts == 0
    means = [_mean(f) for f in _decode(out, tmp_path / "dec")]
    assert DARK_MAX < means[10] < BRIGHT_MIN


@requires_ffmpeg
def test_analyze_reports_the_cut(cut_clip):
    report = analyze(cut_clip)
    assert report.frames == 21
    assert report.duplicates == [10, 12]
    assert report.cuts == [11]
