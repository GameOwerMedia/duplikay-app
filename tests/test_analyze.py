"""--analyze-only and analyze(): report without rendering."""

from __future__ import annotations

import json

import pytest

from duplikay import DedupOptions, analyze
from duplikay.analysis import find_stutter
from duplikay.cli import main

from .conftest import EXAMPLE_CLIP, requires_ffmpeg

pytestmark = requires_ffmpeg


def test_find_stutter_regular_pattern():
    s = find_stutter(list(range(1, 129, 4)), 129)
    assert s is not None
    assert s.period == 4 and s.offsets == [1] and s.confidence == 1.0
    assert s.description == "1 repeated frame every 4 frames"


def test_find_stutter_two_repeats_per_cycle():
    dups = [i for i in range(60) if i % 6 in (2, 3)]
    s = find_stutter(dups, 60)
    assert s is not None and s.period == 6 and s.offsets == [2, 3]
    assert s.description == "2 repeated frames every 6 frames"


def test_find_stutter_needs_a_pattern():
    assert find_stutter([], 100) is None
    assert find_stutter([3, 50], 100) is None
    assert find_stutter([2, 3, 11, 29, 30, 47, 71, 72, 90], 100) is None


def test_analyze_clip_with_every_frame_doubled(dup_clip, tmp_path):
    report = analyze(dup_clip)
    assert report.frames == 40
    assert report.duplicates == list(range(1, 40, 2))
    assert report.stutter is not None and report.stutter.period == 2
    assert report.cuts == []
    assert not list(tmp_path.glob("*_dedup.mp4"))  # nothing rendered


def test_analyze_clean_clip(clean_clip):
    report = analyze(clean_clip)
    assert report.duplicates == []
    assert report.stutter is None
    assert report.to_dict()["frames_after_remove"] == 30


@pytest.mark.skipif(not EXAMPLE_CLIP.exists(), reason="example clip not present")
def test_analyze_example_clip_has_period_four():
    report = analyze(EXAMPLE_CLIP)
    assert report.frames == 129
    assert report.duplicate_count == 32
    assert report.duplicates == list(range(1, 129, 4))
    assert report.stutter is not None
    assert report.stutter.period == 4
    assert report.stutter.offsets == [1]
    assert report.stutter.confidence >= 0.9
    assert report.cuts == []


def test_cli_analyze_only_json(dup_clip, tmp_path, capsys):
    out = tmp_path / "never.mp4"
    assert main([str(dup_clip), "-o", str(out), "--analyze-only", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["frames"] == 40
    assert data["duplicate_count"] == 20
    assert data["duplicates"][:3] == [1, 3, 5]
    assert data["stutter"]["period"] == 2
    assert data["cuts"] == [] and data["cut_count"] == 0
    assert not out.exists()


def test_cli_analyze_only_text(dup_clip, capsys):
    assert main([str(dup_clip), "--analyze-only"]) == 0
    text = capsys.readouterr().out
    assert "duplicates  20" in text
    assert "1 repeated frame every 2 frames" in text
    assert not dup_clip.with_name("dup_dedup.mp4").exists()


def test_analyze_uses_the_given_thresholds(dup_clip):
    report = analyze(dup_clip, DedupOptions(ssim_threshold=1.0, hash_threshold=0))
    assert report.settings["ssim_threshold"] == 1.0
    assert report.duplicate_count <= 20
