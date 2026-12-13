
"""Tests for --mode interpolate and --mode blend (keeping the input length)."""

from __future__ import annotations

import json
import subprocess
from fractions import Fraction

import pytest

from duplikay import DedupOptions, probe, process_video
from duplikay.cli import main

from .conftest import EXAMPLE_CLIP, requires_ffmpeg

pytestmark = requires_ffmpeg


def count_frames(path) -> int:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return int(out.stdout.strip())


@pytest.mark.parametrize("mode", ["interpolate", "blend"])
def test_fill_modes_keep_frame_count_fps_and_duration(dup_clip, tmp_path, mode):
    out = tmp_path / f"{mode}.mp4"
    src = probe(dup_clip)
    res = process_video(dup_clip, out, DedupOptions(mode=mode))
    assert res.frames_in == 40
    assert res.frames_out == 40
    assert res.frames_filled == 20
    assert count_frames(out) == count_frames(dup_clip) == 40
    info = probe(out)
    assert info.fps == src.fps == Fraction(24)
    assert info.duration == pytest.approx(src.duration, abs=0.05)


@pytest.mark.parametrize("mode", ["interpolate", "blend"])
def test_fill_modes_on_clip_without_duplicates(clean_clip, tmp_path, mode):
    out = tmp_path / f"{mode}.mp4"
    res = process_video(clean_clip, out, DedupOptions(mode=mode))
    assert res.frames_filled == 0
    assert count_frames(out) == 30


def test_remove_mode_still_shortens(dup_clip, tmp_path):
    out = tmp_path / "remove.mp4"
    res = process_video(dup_clip, out, DedupOptions(mode="remove"))
    assert res.frames_out == 20
    assert count_frames(out) == 20
    assert probe(out).duration < probe(dup_clip).duration - 0.5
    default = process_video(dup_clip, tmp_path / "default.mp4")
    assert default.mode == "remove" and default.frames_out == 20


@pytest.mark.parametrize("mode", ["interpolate", "blend"])
def test_fill_modes_ignore_mpdecimate(dup_clip, tmp_path, mode):
    res = process_video(dup_clip, tmp_path / "o.mp4", DedupOptions(mode=mode, mpdecimate=True))
    assert res.frames_after_mpdecimate == 40
    assert res.frames_out == 40


def test_trailing_duplicates_are_filled(tmp_path):
    from .conftest import write_clip

    clip = write_clip(tmp_path / "tail.mp4", [0, 1, 2, 3, 3, 3])
    for mode in ("interpolate", "blend"):
        out = tmp_path / f"{mode}.mp4"
        res = process_video(clip, out, DedupOptions(mode=mode))
        assert res.frames_out == 6
        assert count_frames(out) == 6


def test_unknown_mode_is_rejected(dup_clip, tmp_path):
    with pytest.raises(ValueError):
        process_video(dup_clip, tmp_path / "o.mp4", DedupOptions(mode="drop"))


def test_cli_mode_option(dup_clip, tmp_path, capsys):
    out = tmp_path / "cli.mp4"
    assert main([str(dup_clip), "-o", str(out), "--mode", "blend", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["mode"] == "blend"
    assert data["frames_out"] == 40
    assert count_frames(out) == 40


@pytest.mark.skipif(not EXAMPLE_CLIP.exists(), reason="example clip not present")
@pytest.mark.parametrize("mode", ["interpolate", "blend"])
def test_example_clip_fill_modes_keep_129_frames(tmp_path, mode):
    out = tmp_path / "example.mp4"
    res = process_video(EXAMPLE_CLIP, out, DedupOptions(mode=mode))
    assert res.frames_in == 129
    assert res.frames_filled == 32
    assert count_frames(out) == 129

