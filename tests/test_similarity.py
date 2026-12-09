from pathlib import Path

import numpy as np
import pytest

from duplikay.similarity import find_duplicates, sorted_frames, ssim

from .conftest import draw_frame


def _save(folder: Path, states: list[int]) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for k, s in enumerate(states, start=1):
        p = folder / f"{k:04d}.png"
        draw_frame(s).save(p)
        paths.append(p)
    return paths


def test_identical_frames_are_dropped(tmp_path):
    paths = _save(tmp_path, [0, 0, 1, 1, 1, 2])
    dropped = find_duplicates(paths)
    assert [p.name for p in dropped] == ["0002.png", "0004.png", "0005.png"]


def test_distinct_frames_are_kept(tmp_path):
    paths = _save(tmp_path, list(range(8)))
    assert find_duplicates(paths) == []


def test_aba_flicker_caught_with_history(tmp_path):
    # A B A: the third frame repeats the first one.
    paths = _save(tmp_path, [0, 1, 0])
    assert [p.name for p in find_duplicates(paths, history=2)] == ["0003.png"]
    assert find_duplicates(paths, history=1) == []


def test_first_frame_always_kept(tmp_path):
    paths = _save(tmp_path, [5, 5, 5])
    dropped = find_duplicates(paths)
    assert paths[0] not in dropped and len(dropped) == 2


def test_compression_noise_counts_as_duplicate(tmp_path):
    # The same picture stored losslessly and as a JPEG: what a re-encoded
    # repeated frame looks like.
    a, b = tmp_path / "1.png", tmp_path / "2.jpg"
    draw_frame(3).save(a)
    draw_frame(3).save(b, quality=85)
    assert find_duplicates([a, b]) == [b]


def test_ssim_identity_and_shape_mismatch():
    a = np.zeros((32, 32), dtype=np.uint8)
    assert ssim(a, a) == pytest.approx(1.0)
    assert ssim(a, np.zeros((16, 16), dtype=np.uint8)) == 0.0


@pytest.mark.parametrize(
    "kwargs", [{"history": 0}, {"ssim_threshold": 0.0}, {"ssim_threshold": 1.5}, {"hash_threshold": -1}]
)
def test_invalid_arguments(tmp_path, kwargs):
    paths = _save(tmp_path, [0, 1])
    with pytest.raises(ValueError):
        find_duplicates(paths, **kwargs)


def test_sorted_frames(tmp_path):
    _save(tmp_path, [0, 1, 2])
    assert [p.name for p in sorted_frames(tmp_path)] == ["0001.png", "0002.png", "0003.png"]
