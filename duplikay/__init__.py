"""DupliKay: remove duplicate and frozen frames from generated video clips."""

from .fill import FILL_MODES
from .pipeline import DedupOptions, DedupResult, process_video
from .probe import VideoInfo, probe

__all__ = ["FILL_MODES", "DedupOptions", "DedupResult", "VideoInfo", "probe", "process_video"]
__version__ = "0.2.0"
