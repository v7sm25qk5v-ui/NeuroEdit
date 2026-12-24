"""Source timing shared by import, preview, relinking and export."""
from __future__ import annotations

import ctypes
import importlib.util
import math
import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class VideoProbe:
    frame_count: int
    width: int
    height: int
    fps: float
    video_end: float | None = None

    @property
    def duration(self) -> float:
        return self.video_end or self.frame_count / self.fps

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


_cv2_load_lock = threading.Lock()


def preload_cv2() -> None:
    """Load OpenCV's libraries without the GIL, for a worker about to import cv2.

    macOS verifies about 100 MB of libraries on the first load, which can take
    seconds, and `import cv2` holds the GIL (so freezes the window) meanwhile.
    Calling dlopen as a foreign function releases it; `ctypes.CDLL(path)` does not.
    """
    if sys.platform != "darwin" or "cv2" in sys.modules:
        return
    # One thread at a time: a second one would wait inside the loader with the GIL.
    with _cv2_load_lock:
        if "cv2" in sys.modules:
            return
        try:
            spec = importlib.util.find_spec("cv2")
            dlopen = ctypes.CDLL(None).dlopen
            dlopen.argtypes, dlopen.restype = [ctypes.c_char_p, ctypes.c_int], ctypes.c_void_p
            for folder in spec.submodule_search_locations or ():
                for library in Path(folder).glob("cv2*.so"):
                    dlopen(os.fsencode(library), os.RTLD_NOW)
        except Exception:  # noqa: BLE001 - only a head start; the import reports problems
            pass


def probe_video(path: Path) -> VideoProbe | None:
    preload_cv2()
    try:
        import cv2
    except ImportError:
        return None

    try:
        cap = cv2.VideoCapture(str(path))
        try:
            probe = VideoProbe.from_capture(cap)
        finally:
            cap.release()
        if probe is not None:
            fps = probe.fps
            # Ordinary integer and broadcast rates take the metadata-only path.
            if not fps.is_integer() and not math.isclose(fps * 1.001, round(fps * 1.001)):
                end = _packet_end(path)
                if end is not None:
                    return VideoProbe(probe.frame_count, probe.width, probe.height, fps, end)
        return probe
    except (cv2.error, OSError):
        return None


def _packet_end(path: Path) -> float | None:
    """VFR average FPS can include decoder delay. Read the last video PTS
    and duration without decoding the movie or counting trailing audio.
    """
    from neuroedit_desktop.exporter import resolve_ffmpeg

    ffmpeg = resolve_ffmpeg()
    if not ffmpeg:
        return None
    try:
        result = subprocess.run([
            ffmpeg, "-v", "error", "-sseof", "-0.5", "-i", str(path),
            "-map", "0:v:0", "-copyts", "-start_at_zero", "-c", "copy",
            "-frames:v", "512", "-f", "framecrc", "-",
        ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=5)
        lines = result.stdout.splitlines()
        base = next(line.split(b":")[1] for line in lines if line.startswith(b"#tb 0:"))
        numerator, denominator = map(int, base.split(b"/"))
        packets = [line.split(b",") for line in lines if line.startswith(b"0,")]
        if not packets or len(packets) >= 512:
            return None
        pts, duration = max((int(row[2]), int(row[3])) for row in packets)
        if duration > 0 and denominator > 0 and pts >= 0:
            return (pts + duration) * numerator / denominator
    except (OSError, subprocess.SubprocessError, StopIteration, ValueError, IndexError):
        pass
    return None


class FrameReader:
    """One decoded frame and one grabbed lookahead per OpenCV capture."""

    def __init__(self, probe: VideoProbe) -> None:
        self.probe = probe
        self.source_s = -1.0
        self._frame = None
        self._index = -1
        self._next_s = None
        self.cfr = True

    def read(self, cap, time_s: float, *, stop_s: float = math.inf, cancelled=None):
        """Sample the nearest CFR frame, or the displayed frame for irregular PTS."""
        import cv2

        time_s = max(0.0, min(time_s, stop_s - 1e-7))
        if self.cfr:
            fps = self.probe.fps
            index = min(int(time_s * fps + 0.5), self.probe.frame_count - 1)
            if index / fps >= stop_s:
                index = max(0, index - 1)
            if index == self._index:
                return self._frame if self.probe.covers(time_s) else None
            # Short advances share GOP decoding and skip colour conversion.
            delta = index - self._index
            if self._index >= 0 and 0 < delta <= min(60, fps):
                for _ in range(delta):
                    if (cancelled and cancelled()) or not cap.grab():
                        return None
                actual = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            elif cap.set(cv2.CAP_PROP_POS_MSEC, index * 1000 / fps) and cap.grab():
                actual = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            else:
                actual = -1.0
            if abs(actual - index / fps) <= 0.001 and actual < stop_s:
                if not self.probe.covers(time_s):
                    return None
                ok, frame = cap.retrieve()
                if not ok:
                    return None
                self._index, self.source_s, self._frame = index, actual, frame
                return frame
            # OpenCV converts even POS_MSEC seeks to an index using average
            # FPS. A successful seek can be seconds away from the right frame.
            self.cfr = False
            self._frame = None
        return self._read_by_pts(cap, time_s, cancelled)

    def _read_by_pts(self, cap, target: float, cancelled):
        import cv2

        if self._frame is None or not 0 <= target - self.source_s <= 1:
            # Bracket the seek by observed timestamps, not nominal FPS. This
            # keeps jumps near the end of a long recording off the linear path.
            low, high = 0, self.probe.frame_count - 1
            index = min(high, int(target * self.probe.fps))
            best = None
            while low <= high:
                if cancelled and cancelled():
                    return None
                if cap.set(cv2.CAP_PROP_POS_FRAMES, index) and cap.grab():
                    pts = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
                    if 0 <= pts <= target + 1e-8:
                        best = index
                        if target - pts <= 1:
                            break
                        low = index + 1
                    else:
                        high = index - 1
                else:
                    high = index - 1
                index = (low + high) // 2
            else:
                if best is None or not cap.set(cv2.CAP_PROP_POS_FRAMES, best) or not cap.grab():
                    return None
            self._next_s = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            self._frame = None

        while True:
            if cancelled and cancelled():
                return None
            if self._next_s is None:
                if not cap.grab():
                    # Repeating the last presentation interval is valid only
                    # at EOF. A broken decoder must not silently freeze output.
                    if cap.get(cv2.CAP_PROP_POS_FRAMES) < self.probe.frame_count:
                        return None
                    return self._frame
                self._next_s = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
                if not math.isfinite(self._next_s) or self._next_s <= self.source_s:
                    return None
            if self._next_s > target + 1e-8:
                return self._frame
            ok, frame = cap.retrieve()
            if not ok:
                return None
            self.source_s, self._frame, self._next_s = self._next_s, frame, None
            if self.source_s >= target - 1e-8:
                return self._frame


def frames_from(cap, start_s: float):
    """Iterate from the displayed seed frame, including any grabbed lookahead."""
    import cv2

    if start_s > 0:
        probe = VideoProbe.from_capture(cap)
        if probe is None:
            return
        reader = FrameReader(probe)
        seed = reader.read(cap, start_s)
        if seed is None:
            return
        yield reader.source_s, seed
        if reader._next_s is not None:
            ok, frame = cap.retrieve()
            if not ok:
                return
            yield reader._next_s, frame
    while True:
        ok, frame = cap.read()
        if not ok or frame is None:
            return
        yield cap.get(cv2.CAP_PROP_POS_MSEC) / 1000, frame
