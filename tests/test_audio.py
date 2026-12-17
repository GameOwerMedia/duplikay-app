"""Audio handling: interpolate and blend copy the soundtrack, remove drops it."""

from __future__ import annotations

import json
import subprocess

import pytest

from duplikay import DedupOptions, probe, process_video

from .conftest import requires_ffmpeg, write_clip

pytestmark = requires_ffmpeg


def streams(path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-count_packets", "-show_entries",
         "stream=codec_type,codec_name,sample_rate,channels,duration,nb_read_packets",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(out.stdout)
    return {s["codec_type"]: s for s in data["streams"]}


@pytest.fixture
def audio_clip(tmp_path):
    """24 fps, 48 frames (2 s): 24 motion states shown twice, with a 440 Hz AAC tone."""
    return write_clip(tmp_path / "audio.mp4", [i // 2 for i in range(48)], audio=True)


@pytest.mark.parametrize("mode", ["interpolate", "blend"])
def test_fill_modes_copy_audio_unchanged(audio_clip, tmp_path, mode):
    out = tmp_path / f"{mode}.mp4"
    res = process_video(audio_clip, out, DedupOptions(mode=mode))
    assert res.audio == "copied"
    assert res.frames_out == 48
    src, dst = streams(audio_clip), streams(out)
    assert "audio" in dst
    for key in ("codec_name", "sample_rate", "channels", "nb_read_packets"):
        assert dst["audio"][key] == src["audio"][key], key
    assert float(dst["audio"]["duration"]) == pytest.approx(float(src["audio"]["duration"]), abs=0.01)
    # A/V sync: the video keeps its length, so it still matches the soundtrack
    assert int(dst["video"]["nb_read_packets"]) == 48
    assert float(dst["video"]["duration"]) == pytest.approx(2.0, abs=0.05)
    assert float(dst["audio"]["duration"]) == pytest.approx(float(dst["video"]["duration"]), abs=0.1)
    assert probe(out).has_audio


def test_remove_mode_drops_audio(audio_clip, tmp_path):
    out = tmp_path / "remove.mp4"
    res = process_video(audio_clip, out, DedupOptions(mode="remove"))
    assert res.audio == "dropped"
    assert res.frames_out == 24
    assert "audio" not in streams(out)


@pytest.mark.parametrize("mode", ["remove", "blend"])
def test_clip_without_audio_stays_silent(dup_clip, tmp_path, mode):
    out = tmp_path / f"{mode}.mp4"
    res = process_video(dup_clip, out, DedupOptions(mode=mode))
    assert res.audio == "none"
    assert "audio" not in streams(out)
