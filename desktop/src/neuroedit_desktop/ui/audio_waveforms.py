"""In-memory peak envelopes for narration and music, decoded off the GUI thread."""
from __future__ import annotations

import math
import subprocess
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QLineF, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen

from neuroedit_desktop.models import AudioTrack

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="timeline-audio")
_MAX_BINS = 4096
_RATE = 48000
_Key = tuple[str, float]


def _peaks(path: str, duration: float) -> tuple[float, ...]:
    """One peak per 10 ms or longer for long tracks. Never buffer raw audio."""
    try:
        if not Path(path).is_file():
            return ()
        from neuroedit_desktop.exporter import require_ffmpeg

        samples = max(480, math.ceil(duration * _RATE / _MAX_BINS))
        count = math.ceil(duration * _RATE / samples)
        key = "lavfi.astats.Overall.Peak_level="
        result = subprocess.run(
            [require_ffmpeg(), "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file",
             "-i", str(Path(path).absolute()), "-map", "0:a:0",
             "-af", f"aresample={_RATE},atrim=end={duration},asetnsamples=n={samples}:p=0,"
                    "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level,"
                    f"ametadata=print:key={key[:-1]}:file=-",
             "-frames:a", str(count), "-f", "null", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=12, check=True,
        )
        # Square-root amplitude keeps quiet speech legible. A track can extend
        # beyond its source, so leave that tail silent rather than stretching it.
        peaks = [min(1.0, 10 ** (float(line[len(key):]) / 40))
                 for line in result.stdout.splitlines() if line.startswith(key.encode())]
        return tuple(peaks[:count] + [0.0] * (count - len(peaks))) if peaks else ()
    except (OSError, RuntimeError, ValueError, OverflowError, subprocess.SubprocessError):
        return ()


class AudioWaveforms(QObject):
    changed = Signal()

    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._data: dict[_Key, tuple[float, ...] | None] = {}
        self._job: Future | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._advance)

    def clear(self) -> None:
        self._timer.stop()
        self._data.clear()
        if self._job is not None:
            self._job.cancel()
            self._job = None

    def set_tracks(self, tracks: list[AudioTrack]) -> None:
        if not tracks and not self._data:
            return
        keys = [(t.path, t.duration) for t in tracks if t.path and 0 < t.duration <= 86400]
        if self._data.keys() == set(keys):
            return
        self._data = {key: self._data.get(key) for key in keys}
        if None in self._data.values():
            # Debounce rapid duration changes without delaying unrelated refreshes.
            self._timer.start()

    def _advance(self) -> None:
        if self._job is not None:
            if not self._job.done():
                return
            if self._key in self._data:
                self._data[self._key] = self._job.result()
                self.changed.emit()
            self._job = None
        for key, peaks in self._data.items():
            if peaks is None:
                self._key = key
                self._job = _executor.submit(_peaks, *key)
                return
        self._timer.stop()

    def paint(self, painter: QPainter, track: AudioTrack, rect: QRectF, color: str) -> None:
        peaks = self._data.get((track.path, track.duration))
        if not peaks or rect.width() < 16 or rect.height() < 28:
            return
        # Keep bins aligned to the clip even when only part of it is visible.
        bars = min(len(peaks), int(rect.width() / 3))
        stride = rect.width() / bars
        visible = painter.clipBoundingRect() if painter.hasClipping() else rect
        first = max(0, math.floor((visible.left() - rect.left()) / stride))
        last = min(bars, math.ceil((visible.right() - rect.left()) / stride))
        base = rect.bottom() - 4
        lines = []
        for i in range(first, last):
            x = rect.left() + (i + 0.5) * stride
            peak = max(peaks[i * len(peaks) // bars:(i + 1) * len(peaks) // bars])
            if peak and rect.left() + 5 <= x <= rect.right() - 5:
                lines.append(QLineF(x, base - peak * 14, x, base))
        if lines:
            pen = QPen(QColor(color), 1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLines(lines)
