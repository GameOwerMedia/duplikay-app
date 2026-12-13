import json
from fractions import Fraction

import pytest

from duplikay import DedupOptions, probe, process_video
from duplikay.cli import main

from .conftest import EXAMPLE_CLIP, requires_ffmpeg

pytestmark = requires_ffmpeg


def test_probe(clean_clip):
    info = probe(clean_clip)
    assert (info.width, info.height) == (320, 180)
    assert info.fps == Fraction(24)
    assert info.frames == 30
    assert not info.has_audio


def test_removes_repeated_frames(dup_clip, tmp_path):
    out = tmp_path / "out.mp4"
    res = process_video(dup_clip, out)
    assert res.frames_in == 40
    assert res.frames_out == 20
    info = probe(out)
    assert info.frames == 20
    assert info.fps == Fraction(24)
    assert (info.width, info.height) == (320, 180)


def test_keeps_genuine_motion(clean_clip, tmp_path):
    res = process_video(clean_clip, tmp_path / "out.mp4")
    assert res.frames_out == res.frames_in == 30


def test_without_mpdecimate(dup_clip, tmp_path):
    res = process_video(dup_clip, tmp_path / "out.mp4", DedupOptions(mpdecimate=False))
    assert res.frames_after_mpdecimate == 40
    assert res.frames_out == 20


def test_refuses_to_overwrite(dup_clip, tmp_path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x")
    with pytest.raises(FileExistsError):
        process_video(dup_clip, out)
    assert process_video(dup_clip, out, overwrite=True).frames_out == 20


def test_refuses_input_as_output(dup_clip):
    with pytest.raises(ValueError):
        process_video(dup_clip, dup_clip, overwrite=True)


def test_default_output_name_and_workdir(dup_clip, tmp_path):
    work = tmp_path / "work"
    res = process_video(dup_clip, workdir=work, keep_workdir=True)
    assert res.output_path.endswith("dup_dedup.mp4")
    assert len(list((work / "frames").glob("k_*.png"))) == 20


def test_odd_dimensions(tmp_path):
    from .conftest import write_clip

    clip = write_clip(tmp_path / "odd.mp4", [0, 0, 1, 1, 2, 2], size=(321, 181))
    res = process_video(clip, tmp_path / "out.mp4")
    assert res.frames_out == 3


def test_missing_input(tmp_path):
    with pytest.raises(FileNotFoundError):
        process_video(tmp_path / "nope.mp4")


def test_cli_json(dup_clip, tmp_path, capsys):
    out = tmp_path / "cli.mp4"
    assert main([str(dup_clip), "-o", str(out), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["frames_in"] == 40 and data["frames_out"] == 20
    assert data["reduction_percent"] == 50.0


def test_cli_error_exit_code(tmp_path, capsys):
    assert main([str(tmp_path / "missing.mp4")]) == 1
    assert "error" in capsys.readouterr().err


@pytest.mark.skipif(not EXAMPLE_CLIP.exists(), reason="example clip not present")
def test_example_clip(tmp_path):
    """The bundled AI clip repeats every fourth frame: 129 frames -> 97."""
    res = process_video(EXAMPLE_CLIP, tmp_path / "example_dedup.mp4")
    assert res.frames_in == 129
    assert res.frames_out == 97
    assert res.fps == 24.0



@pytest.mark.skipif(not EXAMPLE_CLIP.exists(), reason="example clip not present")
@pytest.mark.parametrize(("name", "frames_out"), [("car_turn.mp4", 105), ("fox_walk.mp4", 96)])
def test_real_world_example_clips(tmp_path, name, frames_out):
    """The two AI-generated clips shown at the top of the README (129 frames each)."""
    res = process_video(EXAMPLE_CLIP.with_name(name), tmp_path / "out.mp4")
    assert (res.frames_in, res.frames_out) == (129, frames_out)


@pytest.mark.skipif(not EXAMPLE_CLIP.exists(), reason="example clip not present")
def test_already_clean_example_keeps_all_frames(tmp_path):
    clip = EXAMPLE_CLIP.with_name("ai_dup_small_mpdecimated.mp4")
    res = process_video(clip, tmp_path / "out.mp4")
    assert (res.frames_in, res.frames_out) == (106, 106)


@pytest.mark.skipif(not EXAMPLE_CLIP.exists(), reason="example clip not present")
def test_slow_motion_test_pattern_is_cut_by_default(tmp_path):
    """Documents the known limitation: near-static footage loses most frames,
    and the conservative settings from the README keep (nearly) all of them."""
    clip = EXAMPLE_CLIP.with_name("testsrc_2s_720p30.mp4")
    default = process_video(clip, tmp_path / "default.mp4")
    assert default.frames_out < 20
    safe = process_video(
        clip, tmp_path / "safe.mp4", DedupOptions(mpdecimate=False, ssim_threshold=0.999)
    )
    # The decoded test pattern differs slightly between ffmpeg builds: on Linux and
    # Windows the conservative settings keep all 60 frames, on macOS CI they kept 55.
    # So check what matters: safe mode keeps clearly more frames than the default
    # cut and loses only a few frames of the 60 (at most 10%).
    assert safe.frames_in == 60
    assert safe.frames_out >= 0.9 * safe.frames_in
    assert safe.frames_out >= 2 * default.frames_out
