"""DupliKay: remove duplicate and frozen frames from generated video clips."""

from .pipeline import DedupOptions, DedupResult, process_video
from .probe import VideoInfo, probe

__all__ = ["DedupOptions", "DedupResult", "VideoInfo", "probe", "process_video"]
__version__ = "0.2.0"
