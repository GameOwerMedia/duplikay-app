"""Thin, dependency-free wrappers around the ffmpeg and ffprobe executables."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path


class FFmpegNotFoundError(RuntimeError):
    """Raised when ffmpeg or ffprobe is not available."""


class FFmpegError(RuntimeError):
    """Raised when an ffmpeg or ffprobe call exits with a non-zero status."""


def find_binary(name: str) -> str:
    """Return the path of *name* (``ffmpeg`` or ``ffprobe``).

    The environment variables ``DUPLIKAY_FFMPEG`` and ``DUPLIKAY_FFPROBE`` override
    the lookup on ``PATH``.
    """
    override = os.environ.get(f"DUPLIKAY_{name.upper()}")
    if override:
        if Path(override).is_file():
            return override
        raise FFmpegNotFoundError(f"DUPLIKAY_{name.upper()} points to a missing file: {override}")
    found = shutil.which(name)
    if not found:
        raise FFmpegNotFoundError(
            f"'{name}' was not found on PATH. Install FFmpeg (https://ffmpeg.org/download.html) "
            f"or set DUPLIKAY_{name.upper()} to the executable."
        )
    return found


def run(args: Sequence[str]) -> str:
    """Run a command without a console window and return its stdout.

    Raises :class:`FFmpegError` with the tail of stderr on failure.
    """
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        list(args),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        **kwargs,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip()[-2000:]
        raise FFmpegError(f"{Path(args[0]).name} exited with {proc.returncode}: {tail}")
    return proc.stdout
