"""Source timing shared by import, preview, relinking and export."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class VideoProbe:
    frame_count: int
    width: int
    height: int
    fps: float

    @property
    def duration(self) -> float:
        return self.frame_count / self.fps

    def covers(self, source_time: float) -> bool:
        # Saved trim points can round past the end by half a source frame.
        return source_time <= self.duration + 0.5 / self.fps + 1e-6

    @classmethod
    def from_capture(cls, cap) -> VideoProbe | None:
        import cv2

        if not cap.isOpened():
            return None
        count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        width = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
        height = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not all(math.isfinite(v) and v >= 1 for v in (count, width, height)):
            return None
        if not math.isfinite(fps) or fps <= 0 or not math.isfinite(count / fps):
            return None
        return cls(int(count), int(width), int(height), fps)


def probe_video(path: Path) -> VideoProbe | None:
    try:
        import cv2
    except ImportError:
        return None

    try:
        cap = cv2.VideoCapture(str(path))
        try:
            return VideoProbe.from_capture(cap)
        finally:
            cap.release()
    except (cv2.error, OSError):
        return None
