"""Optional HTTP API (install with ``pip install "duplikay[web]"``).

Run with ``duplikay-web`` and open http://localhost:7860/docs.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

try:
    from fastapi import FastAPI, HTTPException, Query, UploadFile
    from fastapi.responses import FileResponse
    from starlette.background import BackgroundTask
except ModuleNotFoundError as exc:  # pragma: no cover
    raise SystemExit('The web API needs extra packages: pip install "duplikay[web]"') from exc

from . import __version__
from .analysis import analyze
from .pipeline import DedupOptions, process_video

ALLOWED_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
MAX_UPLOAD_MB = int(os.environ.get("DUPLIKAY_MAX_UPLOAD_MB", "500"))

app = FastAPI(title="DupliKay", version=__version__)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": __version__}


def _save_upload(file: UploadFile) -> tuple[Path, Path]:
    """Check the file type, stream the upload into a new temp folder and return (folder, file)."""
    name = Path(file.filename or "upload.mp4").name
    if Path(name).suffix.lower() not in ALLOWED_SUFFIXES:
        raise HTTPException(status_code=400, detail="Unsupported file type")
    tmp = Path(tempfile.mkdtemp(prefix="duplikay_web_"))
    src = tmp / f"input{Path(name).suffix.lower()}"
    limit = MAX_UPLOAD_MB * 1024 * 1024
    written = 0
    with src.open("wb") as fh:
        while chunk := file.file.read(1024 * 1024):
            written += len(chunk)
            if written > limit:
                fh.close()
                shutil.rmtree(tmp, ignore_errors=True)
                raise HTTPException(status_code=413, detail=f"Upload exceeds {MAX_UPLOAD_MB} MB")
            fh.write(chunk)
    return tmp, src


@app.post("/dedup")
def dedup(
    file: UploadFile,
    mode: str = Query("remove", pattern="^(remove|interpolate|blend|retime)$"),
) -> FileResponse:
    """Upload a clip, receive the de-duplicated MP4.

    Frame counts are returned in the ``X-Frames-In`` and ``X-Frames-Out`` headers.
    ``X-Mode``, ``X-Effective-Mode``, ``X-Retimed`` and (on fallback)
    ``X-Fallback-Reason`` report the requested and actual mode.
    """
    name = Path(file.filename or "upload.mp4").name
    tmp, src = _save_upload(file)
    try:
        result = process_video(src, tmp / "output.mp4", DedupOptions(mode=mode))
    except Exception as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    headers = {
        "X-Frames-In": str(result.frames_in),
        "X-Frames-Out": str(result.frames_out),
        "X-Mode": result.mode,
        "X-Effective-Mode": result.effective_mode,
        "X-Retimed": "true" if result.retimed else "false",
    }
    if result.fallback_reason:
        headers["X-Fallback-Reason"] = result.fallback_reason

    return FileResponse(
        result.output_path,
        media_type="video/mp4",
        filename=f"{Path(name).stem}_dedup.mp4",
        headers=headers,
        background=BackgroundTask(shutil.rmtree, tmp, True),
    )


@app.post("/analyze")
def analyze_upload(file: UploadFile) -> dict:
    """Upload a clip, receive a JSON report: duplicate frames, a periodic stutter pattern
    and scene cuts (0-based frame indices). No video is rendered."""
    tmp, src = _save_upload(file)
    try:
        report = analyze(src, DedupOptions(), workdir=tmp)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    data = report.to_dict()
    data["input_path"] = Path(file.filename or "upload").name
    return data


def main() -> None:  # pragma: no cover
    import uvicorn

    host = os.environ.get("DUPLIKAY_HOST", "127.0.0.1")
    port = int(os.environ.get("DUPLIKAY_PORT", "7860"))
    uvicorn.run(app, host=host, port=port)
