import pytest

from .conftest import requires_ffmpeg

pytest.importorskip("fastapi")
pytest.importorskip("multipart")

from fastapi.testclient import TestClient  # noqa: E402

from duplikay.web import app  # noqa: E402

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_rejects_unknown_type():
    r = client.post("/dedup", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 400


@requires_ffmpeg
def test_dedup_roundtrip(dup_clip):
    with dup_clip.open("rb") as fh:
        r = client.post("/dedup", files={"file": ("dup.mp4", fh, "video/mp4")})
    assert r.status_code == 200
    assert r.headers["x-frames-in"] == "40" and r.headers["x-frames-out"] == "20"
    assert r.content[4:8] == b"ftyp"


@requires_ffmpeg
def test_dedup_retime_and_fallback(dup_clip, clean_clip):
    with dup_clip.open("rb") as fh:
        r = client.post("/dedup?mode=retime", files={"file": ("dup.mp4", fh, "video/mp4")})
    assert r.status_code == 200
    assert r.headers["x-frames-in"] == "40" and r.headers["x-frames-out"] == "40"
    assert r.headers["x-mode"] == "retime"
    assert r.headers["x-effective-mode"] == "retime"
    assert r.headers["x-retimed"] == "true"
    assert "x-fallback-reason" not in r.headers
    assert r.content[4:8] == b"ftyp"

    with clean_clip.open("rb") as fh:
        r2 = client.post("/dedup?mode=retime", files={"file": ("clean.mp4", fh, "video/mp4")})
    assert r2.status_code == 200
    assert r2.headers["x-frames-in"] == "30" and r2.headers["x-frames-out"] == "30"
    assert r2.headers["x-mode"] == "retime"
    assert r2.headers["x-effective-mode"] == "interpolate"
    assert r2.headers["x-retimed"] == "false"
    assert "x-fallback-reason" in r2.headers


@requires_ffmpeg
def test_bad_video_returns_422():
    r = client.post("/dedup", files={"file": ("broken.mp4", b"not a video", "video/mp4")})
    assert r.status_code == 422


@requires_ffmpeg
def test_analyze_endpoint(dup_clip):
    with dup_clip.open("rb") as fh:
        r = client.post("/analyze", files={"file": ("dup.mp4", fh, "video/mp4")})
    assert r.status_code == 200
    data = r.json()
    assert data["frames"] == 40 and data["duplicate_count"] == 20
    assert data["stutter"]["period"] == 2
    assert data["input_path"] == "dup.mp4"


def test_analyze_rejects_unknown_type():
    r = client.post("/analyze", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 400
