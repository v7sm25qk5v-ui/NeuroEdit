"""Small, on-demand filmstrip images. Decode off the GUI thread and keep no files."""
from __future__ import annotations

import os
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import monotonic

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from neuroedit_desktop.video_probe import FrameReader, VideoProbe, preload_cv2

ThumbnailKey = tuple[str, int]
_CACHE_SIZE = 192
_CACHE_SECONDS = 45
MAX_VISIBLE_THUMBNAILS = 96
_BATCH_SIZE = 6
# Decode faster without crowding playback off a small laptop's cores.
_DECODE_THREADS = max(1, min(4, (os.cpu_count() or 2) // 2))
_POLL_MS = 12
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="timeline-thumbnails")
_running_decode: Future | None = None


def _decode_thumbnails(path: str, times_ms: list[int], stop: Event) -> dict[int, QImage]:
    if stop.is_set() or not Path(path).is_file():
        return {}
    preload_cv2()
    import cv2

    cap = cv2.VideoCapture()
    frames = {}
    try:
        if not cap.open(path, cv2.CAP_FFMPEG, [
            cv2.CAP_PROP_N_THREADS, _DECODE_THREADS,
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 800,
            cv2.CAP_PROP_READ_TIMEOUT_MSEC, 800,
        ]):
            return {}
        probe = VideoProbe.from_capture(cap)
        if probe is None:
            return {}
        reader = FrameReader(probe)
        for ms in sorted(times_ms):
            if stop.is_set():
                break
            frame = reader.read(cap, ms / 1000, cancelled=stop.is_set)
            if frame is not None:
                height, width = frame.shape[:2]
                scale = min(1.0, 96 / width, 54 / height)
                frame = cv2.resize(frame, (max(1, round(width * scale)), max(1, round(height * scale))),
                                   interpolation=cv2.INTER_AREA)
                height, width = frame.shape[:2]
                frames[ms] = QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888).copy()
    finally:
        cap.release()
    return frames


def _decode_batch(path: str, times: list[int], stop: Event) -> dict[int, QImage]:
    try:
        return _decode_thumbnails(path, times, stop)
    except Exception:
        # Broken/unmounted media should leave the normal clip bar visible.
        return {}


class TimelineThumbnails(QObject):
    changed = Signal()

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._cache: OrderedDict[ThumbnailKey, tuple[float, QImage | None]] = OrderedDict()
        self._wanted: tuple[ThumbnailKey, ...] = ()
        self._active: tuple[Future, list[ThumbnailKey], Event] | None = None
        self._accept_active = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._advance)

    def image(self, key: ThumbnailKey) -> QImage | None:
        entry = self._cache.get(key)
        if entry is not None and entry[0] > monotonic():
            self._cache.move_to_end(key)
            return entry[1]
        if entry is None:
            return None
        if not self._timer.isActive():
            self._timer.start(0)
        # Keep showing the old still while its replacement is decoded, or the
        # strip would go blank every time its entries expire during playback.
        return entry[1]

    def show(self, keys: list[ThumbnailKey]) -> None:
        if not keys:
            self.pause()
            return
        self._wanted = tuple(dict.fromkeys(keys))[:MAX_VISIBLE_THUMBNAILS]
        if self._active is not None:
            _, batch_keys, stop = self._active
            if not any(key in self._wanted for key in batch_keys):
                stop.set()
        if not self._timer.isActive():
            self._timer.start(0)

    def pause(self) -> None:
        self._wanted = ()
        self._timer.stop()
        if self._active is not None:
            self._active[2].set()

    def clear(self) -> None:
        self.pause()
        self._accept_active = False
        self._cache.clear()

    def _advance(self) -> None:
        global _running_decode
        if self._active is not None:
            future, keys, stop = self._active
            if not future.done():
                self._timer.start(_POLL_MS)
                return
            self._active = None
            if self._accept_active:
                frames = future.result()
                exp = monotonic() + _CACHE_SECONDS
                changed = False
                for key in keys:
                    if key in self._wanted:
                        # A cancelled batch may have decoded only some of its
                        # frames. Let the visible strip retry the others.
                        if not stop.is_set() or key[1] in frames:
                            old = self._cache.get(key, (0, None))[1]
                            self._cache[key] = exp, frames.get(key[1])
                            # A file that can no longer be read loses its still.
                            changed |= key[1] in frames or old is not None
                            self._cache.move_to_end(key)
                while len(self._cache) > _CACHE_SIZE:
                    self._cache.popitem(last=False)
                if changed:
                    self.changed.emit()

        now = monotonic()
        pending = [key for key in self._wanted if self._cache.get(key, (0, None))[0] <= now]
        if not pending:
            return
        path = pending[0][0]
        keys = [key for key in pending if key[0] == path][:_BATCH_SIZE]
        # Load one still from each new source before filling its strip. A slow
        # source should not make the entire viewport wait for several seeks.
        seen_paths = {key[0] for key in self._cache}
        unseen = next((key for key in pending if key[0] not in seen_paths), None)
        if unseen is not None:
            path = unseen[0]
            keys = [unseen]
        # Submission is coordinated on the GUI thread. Never enqueue stale work
        # behind another canvas or hand worker ownership to Qt.
        if _running_decode is None or _running_decode.done():
            stop = Event()
            _running_decode = _executor.submit(_decode_batch, path, [key[1] for key in keys], stop)
            self._active = _running_decode, keys, stop
            self._accept_active = True
        self._timer.start(_POLL_MS)
