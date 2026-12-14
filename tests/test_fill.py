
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



def _mad(a, b) -> float:
    import numpy as np

    return float(np.abs(np.asarray(a, dtype=np.float32) - np.asarray(b, dtype=np.float32)).mean())


@pytest.mark.parametrize("mode", ["interpolate", "blend"])
def test_synthesized_slot_is_not_a_repeat_of_the_previous_frame(tmp_path, mode):
    """A filled slot must differ from a plain repeat of the frame before it when there is motion."""
    from PIL import Image

    from duplikay.fill import fill_frames

    def square(x: int):
        im = Image.new("RGB", (96, 64), (0, 0, 0))
        im.paste((255, 255, 255), (x, 20, x + 20, 44))
        return im

    frames = []
    for i, x in enumerate((8, 8, 56)):  # frame 1 is the duplicate slot, the square then jumps
        p = tmp_path / f"f_{i + 1:06d}.png"
        square(x).save(p)
        frames.append(p)
    out = fill_frames(frames, {frames[1]}, mode, tmp_path / "out", tmp_path / "work")
    assert len(out) == 3
    with Image.open(out[0]) as first, Image.open(out[1]) as slot, Image.open(out[2]) as last:
        assert _mad(slot, first) > 1.0, "slot is a plain repeat of the previous frame"
        assert _mad(slot, last) > 1.0, "slot is a plain repeat of the next frame"


@pytest.mark.skipif(not EXAMPLE_CLIP.exists(), reason="example clip not present")
@pytest.mark.parametrize("mode", ["interpolate", "blend"])
def test_example_clip_filled_slots_differ_from_the_repeated_frames(tmp_path, mode):
    """On real footage the duplicate slots must change; elsewhere the output follows the input."""
    import numpy as np
    from PIL import Image

    from duplikay.similarity import find_duplicates, sorted_frames

    def decode(src, name):
        d = tmp_path / name
        d.mkdir()
        subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-i", str(src), "-fps_mode", "passthrough",
             "-vf", "scale=240:135", str(d / "f_%06d.png")],
            check=True,
        )
        return [np.asarray(Image.open(p).convert("RGB"), dtype=np.float32) for p in sorted_frames(d)]

    out = tmp_path / "o.mp4"
    process_video(EXAMPLE_CLIP, out, DedupOptions(mode=mode))
    orig, filled = decode(EXAMPLE_CLIP, "orig"), decode(out, "out")
    full = tmp_path / "full"
    full.mkdir()
    subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(EXAMPLE_CLIP), "-fps_mode", "passthrough",
         str(full / "f_%06d.png")],
        check=True,
    )
    opts = DedupOptions()
    frames = sorted_frames(full)
    dropped = set(find_duplicates(frames, hash_threshold=opts.hash_threshold,
                                  ssim_threshold=opts.ssim_threshold, history=opts.history))
    dups = [i for i, f in enumerate(frames) if f in dropped]
    assert len(dups) == 32
    for i in dups:
        assert _mad(orig[i], orig[i - 1]) < 2.0  # in the input the slot repeats the previous frame
        assert _mad(filled[i], filled[i - 1]) > 2.5  # in the output it moves on
    # away from the slots the output is the input, up to re-encoding noise
    others = [i for i in range(len(orig)) if i not in set(dups)]
    assert max(_mad(filled[i], orig[i]) for i in others) < 3.0
