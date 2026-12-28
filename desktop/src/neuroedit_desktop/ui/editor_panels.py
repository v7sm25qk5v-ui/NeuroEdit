from __future__ import annotations

import math
import os
import time
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QDir, QPoint, QPointF, QRect, QRectF, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileSystemModel,
    QFontComboBox,
    QFormLayout,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QTreeView,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from neuroedit_desktop import diagnostics
from neuroedit_desktop.models import (
    CLIP_SPEEDS,
    MIN_SPLIT,
    ProjectState,
    Slide,
    TimelineMarker,
    VideoClip,
    new_id,
    slide_is_inserted,
    slide_span,
)
from neuroedit_desktop.ui import styles
from neuroedit_desktop.ui.audio_panel import AudioPanel as AudioPanel
from neuroedit_desktop.ui.audio_waveforms import AudioWaveforms
from neuroedit_desktop.ui.edit_gesture import CommitTextEdit, EditGesture
from neuroedit_desktop.ui.styles import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_EMERALD,
    ACCENT_RED,
    ACCENT_SLIDES,
    BG_CARD,
    BG_PRIMARY,
    BG_SECONDARY,
    BG_TERTIARY,
    BORDER,
    BORDER_BRIGHT,
    ON_PRIMARY,
    PLAYHEAD,
    PRIMARY,
    SELECTION_OUTLINE,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    TIMELINE_AUDIO,
    TIMELINE_MARKERS,
    TIMELINE_SLIDES,
    TIMELINE_VIDEO,
)
from neuroedit_desktop.ui.timeline_thumbnails import (
    MAX_VISIBLE_THUMBNAILS,
    ThumbnailKey,
    TimelineThumbnails,
)
from neuroedit_desktop.ui.timeline_utils import fmt_time, project_end_time


def _hex_to_rgba(color_hex: str, alpha: float) -> str:
    value = color_hex.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def project_has_active_audio_tracks(project: ProjectState) -> bool:
    return any(track.duration > 0 and track.volume > 0 for track in project.audio_tracks)


def _section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "section")
    return label


class MediaExplorerPanel(QWidget):
    import_videos_requested = Signal()
    import_images_requested = Signal()
    link_video_folder_requested = Signal()
    file_import_requested = Signal(str)
    clip_selected = Signal(str)

    MEDIA_NAME_FILTERS = [
        "*.mp4", "*.mov", "*.m4v", "*.avi", "*.webm", "*.mpg", "*.mpeg",
        "*.png", "*.jpg", "*.jpeg", "*.heic", "*.bmp", "*.webp",
    ]

    def __init__(self, project: ProjectState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.setObjectName("mediaExplorer")
        self.setMinimumWidth(230)

        title = QLabel("Media Explorer")
        title.setProperty("role", "title")
        hint = QLabel("Original files stay in their folder. Double-click a clip to jump to it.")
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)

        import_video = QPushButton("Add Video Files…")
        import_video.setToolTip("Add videos by reference; the original files are not copied.")
        link_video_folder = QPushButton("Link Video Folder…")
        link_video_folder.setToolTip(
            "Add videos from a folder by reference; the original files stay there."
        )
        import_image = QPushButton("Import Images")
        for button, symbol in (
            (import_video, "plus"), (link_video_folder, "folder"), (import_image, "photo"),
        ):
            button.setProperty("importAction", True)
            styles.set_symbol(button, symbol)
        import_video.clicked.connect(lambda _checked=False: self.import_videos_requested.emit())
        link_video_folder.clicked.connect(
            lambda _checked=False: self.link_video_folder_requested.emit()
        )
        import_image.clicked.connect(lambda _checked=False: self.import_images_requested.emit())

        import_row = QVBoxLayout()
        import_row.setSpacing(6)
        import_row.addWidget(import_video)
        import_row.addWidget(link_video_folder)
        import_row.addWidget(import_image)

        self.clip_list = QListWidget()
        self.clip_list.setObjectName("mediaClips")
        self.clip_list.itemDoubleClicked.connect(self._clip_activated)
        self._clip_rows: list[tuple[str, str, str]] = []

        select_clip = QPushButton("Jump to Selected Clip")
        select_clip.clicked.connect(self._select_current_clip)

        self.path_label = QLabel("")
        self.path_label.setProperty("role", "muted")
        self.path_label.setWordWrap(True)

        home_btn = QPushButton("Home")
        movies_btn = QPushButton("Movies")
        up_btn = QPushButton("Up")
        for button in (link_video_folder, import_image, select_clip, home_btn, movies_btn, up_btn):
            button.setProperty("role", "quietAction")
        home_btn.clicked.connect(lambda: self._set_root(Path.home()))
        movies_btn.clicked.connect(lambda: self._set_root(Path.home() / "Movies"))
        up_btn.clicked.connect(self._go_up)

        nav_row = QHBoxLayout()
        nav_row.setSpacing(2)
        nav_row.addWidget(_section_label("Files"))
        nav_row.addStretch(1)
        for button, symbol, tip in (
            (home_btn, "house", "Go to your home folder"),
            (movies_btn, "film", "Go to Movies"),
            (up_btn, "chevron.up", "Go up one folder"),
        ):
            button.setToolTip(tip)
            styles.set_symbol(button, symbol, icon_only=True)
            nav_row.addWidget(button)

        self.file_model = QFileSystemModel(self)
        self.file_model.setFilter(
            QDir.Filter.AllDirs | QDir.Filter.Files | QDir.Filter.NoDotAndDotDot
        )
        self.file_model.setNameFilters(self.MEDIA_NAME_FILTERS)
        self.file_model.setNameFilterDisables(False)
        self.file_model.setRootPath(str(Path.home()))

        self.file_tree = QTreeView()
        self.file_tree.setObjectName("mediaFiles")
        self.file_tree.setFrameShape(QFrame.Shape.NoFrame)
        self.file_tree.setMinimumHeight(150)
        self.file_tree.setIndentation(14)
        self.file_tree.setModel(self.file_model)
        self.file_tree.setHeaderHidden(True)
        self.file_tree.setAnimated(True)
        self.file_tree.doubleClicked.connect(self._file_activated)
        for column in range(1, self.file_model.columnCount()):
            self.file_tree.hideColumn(column)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        layout.addWidget(title)
        layout.addWidget(hint)
        layout.addLayout(import_row)
        clip_heading = _section_label("Timeline Media")
        self._clip_section = (clip_heading, self.clip_list, select_clip)
        layout.addWidget(clip_heading)
        layout.addWidget(self.clip_list, 1)
        layout.addWidget(select_clip)
        layout.addLayout(nav_row)
        layout.addWidget(self.path_label)
        layout.addWidget(self.file_tree, 2)

        root = Path.home() / "Movies"
        self._set_root(root if root.exists() else Path.home())
        self.refresh()

    def set_project(self, project: ProjectState) -> None:
        self.project = project
        self.refresh()

    def refresh(self) -> None:
        selected = self.project.active_clip_id
        rows = [
            (
                clip.id,
                f"{clip.name}\n{fmt_time(clip.start_time)}"
                f" - {fmt_time(clip.start_time + clip.display_duration)}"
                f"  ({fmt_time(clip.display_duration)})",
                clip.path,
            )
            for clip in sorted(self.project.clips, key=lambda c: c.start_time)
        ]
        # Most refreshes change no clip. Rebuilding would measure every row again.
        if rows != self._clip_rows:
            self._clip_rows = rows
            self.clip_list.clear()
            for clip_id, text, path in rows:
                item = QListWidgetItem(text)
                item.setToolTip(path)
                item.setData(Qt.ItemDataRole.UserRole, clip_id)
                self.clip_list.addItem(item)
        else:
            # Recount the visible rows if the horizontal scrollbar just appeared.
            self.clip_list.updateGeometries()
        self.clip_list.setCurrentRow(
            next((row for row, (clip_id, *_) in enumerate(rows) if clip_id == selected), -1)
        )
        if self.clip_list.isVisible() and self.clip_list.currentItem() is not None:
            self.clip_list.scrollToItem(self.clip_list.currentItem())
        # Give the first three clips room before the list needs its own scrollbar.
        rows = min(3, self.clip_list.count())
        for widget in self._clip_section:
            widget.setVisible(bool(rows))
        if rows:
            height = self.clip_list.sizeHintForRow(0) * rows
            self.clip_list.setMinimumHeight(height + 2 * self.clip_list.frameWidth())

    def select_current(self) -> None:
        """Highlight the clip under the playhead without rebuilding the list."""
        for row in range(self.clip_list.count()):
            if self.clip_list.item(row).data(Qt.ItemDataRole.UserRole) == self.project.active_clip_id:
                self.clip_list.setCurrentRow(row)
                return

    def _selected_clip_id(self) -> str | None:
        item = self.clip_list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _clip_activated(self, item: QListWidgetItem) -> None:
        self.clip_selected.emit(str(item.data(Qt.ItemDataRole.UserRole)))

    def _select_current_clip(self) -> None:
        clip_id = self._selected_clip_id()
        if clip_id:
            self.clip_selected.emit(clip_id)

    def _set_root(self, path: Path) -> None:
        if not path.exists():
            path = Path.home()
        self._root_path = path
        self.file_tree.setRootIndex(self.file_model.setRootPath(str(path)))
        self.path_label.setText(str(path))

    def set_root_path(self, path: Path) -> None:
        self._set_root(path)

    def _go_up(self) -> None:
        root = getattr(self, "_root_path", Path.home())
        parent = root.parent if root.parent != root else root
        self._set_root(parent)

    def _file_activated(self, index) -> None:
        path = Path(self.file_model.filePath(index))
        if path.is_dir():
            self._set_root(path)
            return
        self.file_import_requested.emit(str(path))


class TimelineCanvas(QWidget):
    seek_requested = Signal(float)
    scrub_requested = Signal(float)
    scrub_finished = Signal(float)
    scrub_cancelled = Signal()
    project_changed = Signal()
    # View state saved with the project (active clip) changed; the document did not.
    view_changed = Signal()
    edit_preview_changed = Signal()
    item_activated = Signal(str, str)  # (kind, item_id)
    selection_changed = Signal(bool)   # True when a timeline item is selected

    LABEL_W = 92
    RULER_H = 30
    TRACK_H = 46
    VIDEO_TRACK_H = 58
    FILMSTRIP_CELL_W = 46
    TRACKS: list[tuple[str, str, str]] = [
        ("video", "Video", TIMELINE_VIDEO),
        ("audio", "Audio", TIMELINE_AUDIO),
        ("slides", "Slides", TIMELINE_SLIDES),
        ("annotations", "Labels", ACCENT_EMERALD),
        ("markers", "Markers", TIMELINE_MARKERS),
    ]

    HANDLE_PX = 6
    MARKER_HIT_PX = 12
    SNAP_PX = 8.0
    INSERT_ICON_W = 26.0
    BLOCK_RADIUS = 6

    # Bound the visible layer in physical pixels, including on Retina displays.
    STATIC_CACHE_MAX_PIXELS = 4_000_000

    def __init__(self, project: ProjectState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self._drag: tuple[str, str, float, float] | None = None
        self._clip_preview_start: float | None = None
        self._clip_preview_positions: dict[str, float] = {}
        # Slides that follow the storyline during a clip drag: its inserted
        # slides and the cover/overlay slides riding on clips.
        self._slide_preview_positions: dict[str, float] = {}
        # (clip id, index among the other storyline items) the drop would use.
        self._clip_preview_move: tuple[str, int] | None = None
        self._clip_press_position: QPointF | None = None
        self._clip_pointer_global = QPoint()
        self.scroll_area: QScrollArea | None = None
        self._clip_scroll_timer = QTimer(self)
        self._clip_scroll_timer.setInterval(30)
        self._clip_scroll_timer.timeout.connect(self._autoscroll_clip_drag)
        self._annotation_lanes_key: tuple | None = None
        self._annotation_lanes_value: dict[str, int] = {}
        # Restore these positions before snapping and rippling from the press.
        self._trim_drag_origin: tuple[VideoClip, list] | None = None
        # True while the button is held after pressing empty space: moves seek.
        self._scrubbing = False
        self._scrub_x: float | None = None
        self._last_scrub_seek: float | None = None
        self._scrub_timer = QTimer(self)
        self._scrub_timer.setSingleShot(True)
        self._scrub_timer.setInterval(33)
        self._scrub_timer.timeout.connect(self._flush_scrub)
        # _drag_document_state() at press, so release can tell a click from an edit.
        self._drag_start_state: tuple | None = None
        self._slide_lanes_key: tuple | None = None
        self._slide_lanes_value: dict[str, int] = {}
        # (slide id, timeline_positions(), clip list) at press while an
        # inserted slide is dragged: each move re-applies from this state.
        self._slide_drag_origin: tuple[str, list, list] | None = None
        # Widget-level selection only — never serialized or snapshotted.
        self.selected_item: tuple[str, str] | None = None  # (kind, item_id)
        self.snap_enabled = True
        # Static layer (everything except playhead + snap guide) rendered to a
        # pixmap so playhead-only repaints during playback/scrub are one blit.
        self._static_cache: QPixmap | None = None
        self._static_cache_key: tuple | None = None
        self._thumbnails = TimelineThumbnails(self)
        self._thumbnails.changed.connect(self._refresh_filmstrip)
        self._waveforms = AudioWaveforms(self)
        self._waveforms.changed.connect(self._refresh_waveforms)
        self._filmstrip_key: tuple | None = None
        self._filmstrip_tiles: list[tuple[ThumbnailKey, QRectF]] = []
        self._snap_indicator_time: float | None = None
        self._hover_item: tuple[str, str] | None = None  # (kind, item_id)
        # Floating delete target (set by RichTimelineWidget) + whether the
        # current drag is hovering it, so a clip can be "dumped" onto it.
        self.trash_target: QWidget | None = None
        self._over_trash = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Timeline")
        self.setAccessibleDescription(
            "Up and Down select items. Enter opens the selected item. "
            "Left and right brackets trim the start and end to the playhead."
        )
        self.refresh_geometry()

    def _set_selection(self, value: tuple[str, str] | None) -> None:
        if value == self.selected_item:
            return
        self.selected_item = value
        if value is None:
            self.setAccessibleName("Timeline")
        else:
            kind, item_id = value
            start, _, label = next(
                row for row in self._timeline_items() if row[1] == (kind, item_id)
            )
            self.setAccessibleName(f"Timeline, selected {kind} {label} at {fmt_time(start)}")
        self.selection_changed.emit(value is not None)

    def _timeline_items(self):
        for clip in self.project.clips:
            yield clip.start_time, ("clip", clip.id), clip.name
        for track in self.project.audio_tracks:
            yield track.start_time, ("audio", track.id), track.name
        for slide in self.project.slides:
            yield slide.start_time, ("slide", slide.id), slide.title
        for ann in self.project.annotations:
            yield ann.frame_time, ("annotation", ann.id), ann.label or ann.type
        for marker in self.project.markers:
            yield marker.time, ("marker", marker.id), marker.label

    def _select_adjacent(self, direction: int) -> None:
        items = sorted(self._timeline_items(), key=lambda row: row[0])
        if not items:
            return
        index = next((i for i, (_, key, _) in enumerate(items) if key == self.selected_item),
                     -1 if direction > 0 else len(items))
        start, key, _ = items[max(0, min(index + direction, len(items) - 1))]
        self._set_selection(key)
        self.seek_requested.emit(start)
        if self.scroll_area is not None:
            kind, item_id = key
            track = ("clip", "audio", "slide", "annotation", "marker").index(kind)
            lane = 0
            if kind == "annotation":
                lane = self._annotation_lanes()[item_id]
            elif kind == "slide":
                lane = self._slide_lanes()[item_id]
            y = self._track_y(track) + self.TRACK_H * lane + self.TRACK_H // 2
            self.scroll_area.ensureVisible(round(start * self.project.zoom) + self.LABEL_W, y)
        self.update()

    def set_project(self, project: ProjectState) -> None:
        if project is not self.project:
            self._thumbnails.clear()
            self._waveforms.clear()
            self._filmstrip_key = None
            self._static_cache_key = None
            self._stop_scrub()
            self._drag = None
            self._drag_start_state = None
            self._trim_drag_origin = None
            self._slide_drag_origin = None
            self._clear_clip_move()
        self.project = project
        self._prune_selection()
        self.refresh_geometry()
        self.update()

    def refresh_geometry(self) -> None:
        # Import, recording and duration edits refresh the current project in place.
        self._waveforms.set_tracks(self.project.audio_tracks)
        self._prune_selection()
        end_time = project_end_time(self.project)
        if self._clip_preview_positions:
            end_time = max(end_time, max(self._clip_preview_positions[c.id] + c.display_duration
                                         for c in self.project.clips))
        # Qt cannot represent larger widgets. Keep the document's times intact
        # while bounding display geometry, including finite values that overflow
        # when multiplied by the zoom.
        width = int(min(16777215, self.LABEL_W + end_time * max(1.0, self.project.zoom) + 1))
        height = self.RULER_H + sum(self._track_heights())
        self.setMinimumSize(max(width, self.LABEL_W + 1), height)
        if self.scroll_area is None:
            self.resize(self.minimumSize())

    def _prune_selection(self) -> None:
        if self.selected_item is None:
            return
        kind, item_id = self.selected_item
        pools = {
            "clip": self.project.clips,
            "audio": self.project.audio_tracks,
            "slide": self.project.slides,
            "annotation": self.project.annotations,
            "marker": self.project.markers,
        }
        if not any(item.id == item_id for item in pools.get(kind, [])):
            self._set_selection(None)

    def paintEvent(self, event) -> None:  # noqa: N802
        paint_start = time.perf_counter()
        painter = QPainter(self)
        painter.setClipRegion(event.region())
        # Floor must match the hit-test floor (1.0) or paint and clicks disagree
        # once zoom-to-fit drops below the old 10 px/s minimum.
        zoom = max(1.0, self.project.zoom)

        # Cache one viewport, even for a multi-hour timeline. Include the
        # requested region for offscreen renders (e.g. widget.grab()).
        bounds = self.visibleRegion().boundingRect().united(event.rect())
        ratio = self.devicePixelRatioF()
        use_cache = bounds.width() * bounds.height() * ratio**2 <= self.STATIC_CACHE_MAX_PIXELS
        if use_cache:
            key = bounds, self._static_fingerprint(zoom)
            if self._static_cache is None or key != self._static_cache_key:
                self._static_cache = self._render_static_layer(zoom, bounds)
                self._static_cache_key = key
            painter.drawPixmap(bounds.topLeft(), self._static_cache)
        else:
            self._static_cache = None
            self._static_cache_key = None
            self._paint_static(painter, zoom)

        if event.rect().intersects(self._filmstrip_band()):
            self._paint_filmstrip(painter, zoom)
        self._paint_snap_indicator(painter, zoom)
        self._paint_playhead(painter, zoom)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(SELECTION_OUTLINE), 2))
            painter.drawRect(self.visibleRegion().boundingRect().adjusted(1, 1, -1, -1))
        diagnostics.record_paint(
            "timeline_paint",
            (time.perf_counter() - paint_start) * 1000.0,
            cached=int(use_cache),
        )

    def _static_fingerprint(self, zoom: float) -> tuple:
        """Everything the static layer depends on. current_time is deliberately
        absent: playhead motion must not invalidate the cache."""
        p = self.project
        return (
            self.width(), self.height(), self.devicePixelRatioF(), zoom,
            p.active_clip_id,
            self.selected_item,
            self._hover_item,
            self._drag[0:2] if self._drag else None,
            tuple(self._clip_preview_positions.items()),
            tuple(self._slide_preview_positions.items()),
            # Over-guidance outlines depend on the goal/talk-length settings.
            p.video_goal, p.target_presentation_minutes,
            tuple(
                (c.id, c.path, c.start_time, c.trim_start, c.trim_end, c.name, c.media_type, c.speed)
                for c in p.clips
            ),
            tuple(
                (t.id, t.path, t.start_time, t.duration, t.name)
                for t in p.audio_tracks
            ),
            tuple(
                (s.id, s.start_time, s.duration, s.title, s.overlay, s.insert)
                for s in p.slides
            ),
            tuple(
                (a.id, a.frame_time, a.ann_duration, a.label, a.type, a.visible, a.color)
                for a in p.annotations
            ),
            tuple((m.id, m.time, m.label, m.color) for m in p.markers),
        )

    def _render_static_layer(self, zoom: float, bounds: QRect) -> QPixmap:
        ratio = self.devicePixelRatioF()
        pixmap = QPixmap(math.ceil(bounds.width() * ratio), math.ceil(bounds.height() * ratio))
        pixmap.setDevicePixelRatio(ratio)
        painter = QPainter(pixmap)
        painter.translate(-bounds.topLeft())
        painter.setClipRect(bounds)
        self._paint_static(painter, zoom)
        painter.end()
        return pixmap

    def _paint_static(self, painter: QPainter, zoom: float) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(QRectF(0, 0, self.width(), self.height()), QColor(BG_SECONDARY))
        end_time = project_end_time(self.project)
        width = self.width()

        painter.fillRect(QRectF(0, 0, width, self.RULER_H), QColor(BG_TERTIARY))
        painter.fillRect(QRectF(0, 0, self.LABEL_W, self.height()), QColor(BG_TERTIARY))
        painter.setPen(QPen(QColor(BORDER), 1))
        painter.drawLine(0, self.RULER_H, width, self.RULER_H)
        painter.drawLine(self.LABEL_W, 0, self.LABEL_W, self.height())

        self._paint_ruler(painter, zoom, end_time)
        self._paint_tracks(painter, zoom)

    def _paint_snap_indicator(self, painter: QPainter, zoom: float) -> None:
        if self._snap_indicator_time is None or self._drag is None:
            return
        x = self.LABEL_W + self._snap_indicator_time * zoom
        pen = QPen(QColor(SELECTION_OUTLINE), 1)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawLine(QPointF(x, 0), QPointF(x, self.height()))

    def _paint_ruler(self, painter: QPainter, zoom: float, end_time: float) -> None:
        step = 1 if zoom >= 150 else 5 if zoom >= 60 else 10 if zoom >= 30 else 30
        painter.setFont(self.font())
        bounds = painter.clipBoundingRect()
        first = max(0, math.floor((bounds.left() - self.LABEL_W - 65) / zoom / step) * step)
        last = min(end_time, bounds.right() / zoom)
        for tick in range(first, max(first, math.ceil(last / step) * step) + step, step):
            x = self.LABEL_W + tick * zoom
            painter.setPen(QPen(QColor(BORDER_BRIGHT), 1))
            painter.drawLine(QPointF(x, self.RULER_H - 14), QPointF(x, self.RULER_H))
            if step * zoom >= 40:
                for part in range(1, 5):
                    minor = x + part * step * zoom / 5
                    painter.drawLine(QPointF(minor, self.RULER_H - 5), QPointF(minor, self.RULER_H))
            painter.setPen(QColor(TEXT_MUTED))
            # Every tick is a whole second, so the tenths would only add noise.
            painter.drawText(
                QRectF(x + 5, self.RULER_H - 20, 60, 14), Qt.AlignmentFlag.AlignVCenter,
                fmt_time(tick).removesuffix(".0"),
            )

    def _paint_tracks(self, painter: QPainter, zoom: float) -> None:
        heights = self._track_heights()
        for idx, (_key, label, color) in enumerate(self.TRACKS):
            track_h = heights[idx]
            y = self._track_y(idx, heights)
            painter.fillRect(
                QRectF(0, y, self.width(), track_h),
                QColor(BG_PRIMARY if idx % 2 else BG_SECONDARY),
            )
            painter.setPen(QPen(QColor(BORDER), 1))
            painter.drawLine(0, y + track_h, self.width(), y + track_h)
            painter.fillRect(QRectF(10, y + track_h / 2 - 6, 3, 12), QColor(color))
            painter.setPen(QColor(TEXT_SECONDARY))
            painter.drawText(QRectF(20, y, self.LABEL_W - 24, track_h), Qt.AlignmentFlag.AlignVCenter, label)

        self._paint_video_blocks(painter, zoom)
        self._paint_slides_on_video_row(painter, zoom)
        self._paint_audio_blocks(painter, zoom)
        self._paint_slide_blocks(painter, zoom)
        self._paint_annotation_blocks(painter, zoom)
        self._paint_markers(painter, zoom)

    def _block_rect(self, start: float, duration: float, track_idx: int, zoom: float) -> QRectF:
        x = self.LABEL_W + start * zoom
        y = self._track_y(track_idx) + 6
        # A short video must not cover its neighbor's body/trim hit targets.
        minimum_width = 1.0 if track_idx == 0 else 28.0
        height = self.VIDEO_TRACK_H if track_idx == 0 else self.TRACK_H
        return QRectF(x, y, max(minimum_width, duration * zoom), height - 12)

    def _track_heights(self, count: int = len(TRACKS)) -> list[int]:
        # A row's top depends only on preceding rows. Video and audio blocks
        # never need to scan the slide or annotation lanes below them.
        heights = [self.TRACK_H] * count
        if count:
            heights[0] = self.VIDEO_TRACK_H
        if count > 2:
            heights[2] = self.TRACK_H * self._slide_lane_count()
        if count > 3:
            heights[3] = self.TRACK_H * (max(self._annotation_lanes().values(), default=0) + 1)
        return heights

    def _track_y(self, track_idx: int, heights: list[int] | None = None) -> int:
        preceding = self._track_heights(track_idx) if heights is None else heights[:track_idx]
        return self.RULER_H + sum(preceding)

    def _slide_lanes(self) -> dict[str, int]:
        # Memoized on slide geometry: paint and hit-testing call this once per
        # slide, which made each repaint O(slides^2) without the cache.
        key = tuple(
            (slide.id, round(slide.start_time, 3), round(slide.duration, 3))
            for slide in self.project.slides
        )
        if key == self._slide_lanes_key:
            return self._slide_lanes_value
        lanes: list[float] = []
        assigned: dict[str, int] = {}
        ordered = sorted(self.project.slides, key=lambda slide: (slide.start_time, slide.id))
        for slide in ordered:
            start = slide.start_time
            end = slide.start_time + max(0.25, slide.duration)
            for lane, lane_end in enumerate(lanes):
                if start >= lane_end - 0.001:
                    lanes[lane] = end
                    assigned[slide.id] = lane
                    break
            else:
                assigned[slide.id] = len(lanes)
                lanes.append(end)
        self._slide_lanes_key = key
        self._slide_lanes_value = assigned
        return assigned

    def _slide_lane_count(self) -> int:
        lanes = self._slide_lanes()
        return max(1, max(lanes.values(), default=0) + 1)

    def _slide_block_rect(self, slide: Slide, zoom: float) -> QRectF:
        lane = self._slide_lanes().get(slide.id, 0)
        x = self.LABEL_W + self._slide_preview_positions.get(slide.id, slide.start_time) * zoom
        y = self._track_y(2) + lane * self.TRACK_H + 6
        return QRectF(x, y, max(28.0, max(0.25, slide.duration) * zoom), self.TRACK_H - 12)

    def _paint_block(
        self,
        painter: QPainter,
        rect: QRectF,
        label: str,
        color: str,
        fill_alpha: int = 46,
        *,
        selected: bool = False,
        hovered: bool = False,
        label_rect: QRectF | None = None,
        ink: str | None = None,
    ) -> None:
        fill = QColor(color)
        if selected:
            fill = fill.lighter(112)
        elif hovered:
            # Subtle lift so the pointer target reads without extra chrome.
            fill = fill.lighter(108)
            fill_alpha += 14
        fill.setAlpha(fill_alpha)
        edge = QColor(color)
        edge.setAlpha(255 if hovered else 170)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, self.BLOCK_RADIUS, self.BLOCK_RADIUS)
        if selected:
            painter.setPen(QPen(QColor(SELECTION_OUTLINE), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, self.BLOCK_RADIUS, self.BLOCK_RADIUS)
        painter.setPen(QColor(ink or TEXT_PRIMARY))
        text_rect = rect.adjusted(8, 0, -8, 0) if label_rect is None else label_rect
        if text_rect.width() > 0:
            text = painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, int(text_rect.width()))
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter, text)

    def _paint_video_blocks(self, painter: QPainter, zoom: float) -> None:
        dragged_id = (
            self._drag[1]
            if self._drag is not None and self._drag[0].startswith("clip")
            else None
        )
        dragged_clip = None
        for clip in self.project.clips:
            if clip.id == dragged_id:
                dragged_clip = clip
                continue
            self._paint_video_clip(painter, clip, zoom, dragging=False)
        if dragged_clip is not None:
            self._paint_video_clip(painter, dragged_clip, zoom, dragging=(
                self._clip_preview_start is not None or self._drag[0] != "clip"
            ))

    def _paint_video_clip(
        self,
        painter: QPainter,
        clip: VideoClip,
        zoom: float,
        *,
        dragging: bool,
    ) -> None:
        start = self._clip_preview_positions.get(clip.id, clip.start_time)
        rect = self._block_rect(start, clip.display_duration, 0, zoom)
        if not rect.intersects(painter.clipBoundingRect().adjusted(-8, -8, 8, 8)):
            return  # Include the drag glow at the edge of the viewport.
        active = clip.id == self.project.active_clip_id
        if dragging:
            glow = rect.adjusted(-7, -7, 7, 7)
            glow_color = QColor(ACCENT_CYAN)
            glow_color.setAlpha(55)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow_color)
            painter.drawRoundedRect(glow, 11, 11)
        color = ACCENT_CYAN if dragging else TIMELINE_VIDEO
        fill_alpha = 110 if dragging else 80 if active else 46
        selected = self.selected_item == ("clip", clip.id)
        hovered = self._hover_item == ("clip", clip.id)
        max_clip_s, _guidance = recommended_continuous_clip_seconds(self.project)
        is_video = clip.media_type == "video"
        over_guidance = is_video and clip.display_duration > max_clip_s
        warning = "over guidance"
        warning_width = painter.fontMetrics().horizontalAdvance(warning) if over_guidance else 0
        show_warning = over_guidance and rect.width() >= warning_width + 42
        label_rect = rect.adjusted(8, 0, -8, 0) if is_video else None
        if label_rect is not None:
            label_rect.setHeight(19)
            if show_warning:
                label_rect.setRight(label_rect.right() - warning_width - 8)
        speed = clip.effective_speed
        title = f"{clip.name} · {speed:g}×" if speed != 1.0 else clip.name
        self._paint_block(
            painter, rect, "" if active else title, color, fill_alpha,
            selected=selected, hovered=hovered,
            label_rect=label_rect,
        )
        if active:
            # The current clip gets a solid title bar and frame, so it reads at
            # a glance in both themes and at every zoom level.
            painter.save()
            painter.setClipRect(QRectF(rect.left(), rect.top(), rect.width(), 19),
                                Qt.ClipOperation.IntersectClip)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(PRIMARY))
            painter.drawRoundedRect(rect, self.BLOCK_RADIUS, self.BLOCK_RADIUS)
            painter.restore()
            title_rect = label_rect or QRectF(rect.left() + 8, rect.top(), rect.width() - 16, 19)
            if title_rect.width() > 0:
                painter.setPen(QColor(ON_PRIMARY))
                painter.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter, painter.fontMetrics().elidedText(
                    title, Qt.TextElideMode.ElideRight, int(title_rect.width())))
            painter.setPen(QPen(QColor(SELECTION_OUTLINE if selected else PRIMARY), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, self.BLOCK_RADIUS, self.BLOCK_RADIUS)
        if over_guidance:
            painter.setPen(QPen(QColor(ACCENT_RED), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(2, 2, -2, -2), self.BLOCK_RADIUS, self.BLOCK_RADIUS)
        if show_warning:
            badge = QRectF(rect.right() - 12 - warning_width, rect.top() + 3, warning_width + 8, 14)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(BG_CARD))
            painter.drawRoundedRect(badge, 4, 4)
            painter.setPen(QColor(ACCENT_RED))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, warning)
        # Slim trim grips, stronger on the clip under the pointer.
        grip = QColor(TEXT_PRIMARY)
        grip.setAlpha(230 if hovered or dragging else 80)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grip)
        if rect.width() > self.HANDLE_PX * 3:
            middle = rect.top() + 19 + (rect.height() - 19) / 2
            for x in (rect.left() + 3, rect.right() - 5):
                painter.drawRoundedRect(QRectF(x, middle - 7, 2, 14), 1, 1)
        if dragging:
            painter.setPen(QPen(QColor(ACCENT_CYAN), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, self.BLOCK_RADIUS, self.BLOCK_RADIUS)

    def _filmstrip_band(self) -> QRect:
        return QRect(self.LABEL_W, self.RULER_H + 25, max(0, self.width() - self.LABEL_W),
                     self.VIDEO_TRACK_H - 34)

    def _refresh_filmstrip(self) -> None:
        # Keep the static backing pixmap and repaint just the visible strip.
        self.update(self._filmstrip_band().intersected(self.visibleRegion().boundingRect()))

    def _on_filmstrip_vertical_scroll(self, top: int) -> None:
        # When the strip scrolls completely out of view it gets no paint event.
        if top > self._filmstrip_band().bottom():
            self._thumbnails.pause()
            self._filmstrip_key = None

    def hideEvent(self, event) -> None:  # noqa: N802
        self._stop_scrub()
        self._thumbnails.pause()
        self._filmstrip_key = None
        super().hideEvent(event)

    def _paint_filmstrip(self, painter: QPainter, zoom: float) -> None:
        viewport = self.visibleRegion().boundingRect().intersected(self._filmstrip_band())
        # A clip being moved can overlap another clip visually. Its normal
        # selection, glow and trim handles should remain the topmost item.
        if viewport.isEmpty() or self._clip_preview_positions:
            self._thumbnails.pause()
            self._filmstrip_key = None
            return
        # The static fingerprint already includes paths, trims, redactions
        # and covering slides. Never reuse tiles without that fingerprint.
        key = (viewport, self._static_cache_key)
        if self._static_cache_key is None or key != self._filmstrip_key:
            videos = tuple(
                (clip.path, clip.start_time, clip.trim_start, clip.display_duration, clip.effective_speed)
                for clip in self.project.clips if clip.media_type == "video"
            )
            redactions = tuple(
                (ann.frame_time, ann.frame_time + ann.ann_duration if ann.ann_duration > 0 else math.inf)
                for ann in self.project.annotations if ann.type == "redact"
            )
            covers = tuple(
                (slide.start_time, slide.start_time + slide_span(slide))
                for slide in self.project.slides if not slide.overlay and not slide_is_inserted(slide)
            )
            self._filmstrip_key = key
            self._filmstrip_tiles = self._layout_filmstrip(viewport, zoom, videos, redactions, covers)
            if not self._scrubbing:
                self._thumbnails.show([tile_key for tile_key, _rect in self._filmstrip_tiles])
        clip_bounds = painter.clipBoundingRect()
        for tile_key, tile in self._filmstrip_tiles:
            if not tile.intersects(clip_bounds):
                continue
            image = self._thumbnails.image(tile_key)
            if image is None:
                continue
            # Fill the tile without distorting tall or wide source footage.
            scale = max(tile.width() / image.width(), tile.height() / image.height())
            w, h = tile.width() / scale, tile.height() / scale
            source = QRectF((image.width() - w) / 2, (image.height() - h) / 2, w, h)
            painter.drawImage(tile, image, source)

    def _layout_filmstrip(self, viewport, zoom, videos, redactions, covers):
        # Use plain clip bars for any source covered by a redaction, including
        # other splits of that source, so thumbnails cannot reveal its raw frames.
        def path_key(path: str) -> str:
            return os.path.normcase(os.path.abspath(path))

        protected = {
            path_key(path) for path, start, _trim_in, duration, _speed in videos
            if any(lo <= start + duration and hi >= start for lo, hi in redactions)
        }
        band = self._filmstrip_band()
        tiles = []
        inset = self.HANDLE_PX + 2
        for path, start, trim_in, duration, speed in videos:
            clip_width = duration * zoom
            if not math.isfinite(clip_width) or clip_width < 30 or not path:
                continue
            clip_left = self.LABEL_W + start * zoom
            left = clip_left + inset
            right = clip_left + clip_width - inset
            if right <= viewport.left() or left >= viewport.right() + 1:
                continue
            if protected and path_key(path) in protected:
                continue
            count = math.ceil((right - left) / self.FILMSTRIP_CELL_W)
            cell = (right - left) / count
            first = max(0, math.floor((viewport.left() - left) / cell))
            last = min(count, math.ceil((viewport.right() + 1 - left) / cell))
            for index in range(first, last):
                x = left + index * cell
                offset = (x - clip_left) / zoom
                tile_start = start + offset
                tile_end = tile_start + cell / zoom
                if any(lo < tile_end and hi > tile_start for lo, hi in covers):
                    continue
                source_ms = (trim_in + (offset + cell / (2 * zoom)) * speed) * 1000
                if not math.isfinite(source_ms):
                    continue
                tiles.append(((path, math.floor(source_ms)), QRectF(x, band.top(), cell - 1, band.height())))
                if len(tiles) == MAX_VISIBLE_THUMBNAILS:
                    return tiles
        return tiles

    def _refresh_waveforms(self) -> None:
        self._static_cache_key = None
        self.update(self.visibleRegion())

    def _paint_audio_blocks(self, painter: QPainter, zoom: float) -> None:
        for track in self.project.audio_tracks:
            rect = self._block_rect(track.start_time, max(0.25, track.duration), 1, zoom)
            selected = self.selected_item == ("audio", track.id)
            hovered = self._hover_item == ("audio", track.id)
            self._paint_block(
                painter, rect, track.name, TIMELINE_AUDIO, 42,
                selected=selected, hovered=hovered,
                label_rect=rect.adjusted(8, 1, -8, -13),
            )
            self._waveforms.paint(painter, track, rect, TIMELINE_AUDIO)

    def _paint_slide_blocks(self, painter: QPainter, zoom: float) -> None:
        for slide in self.project.slides:
            rect = self._slide_block_rect(slide, zoom)
            selected = self.selected_item == ("slide", slide.id)
            hovered = self._hover_item == ("slide", slide.id)
            inserted = slide_is_inserted(slide)
            title = slide.title or "(untitled slide)"
            self._paint_block(
                painter, rect, "" if inserted else title, TIMELINE_SLIDES, 42,
                selected=selected, hovered=hovered,
            )
            if inserted:
                self._paint_inserted_slide_face(painter, rect, title)

    def _paint_inserted_slide_face(self, painter: QPainter, rect: QRectF, title: str) -> None:
        """Title on the left; in the middle an icon of the slide pushing the
        clips on either side apart: |<-[]->|."""
        cx, cy = rect.center().x(), rect.center().y()
        half = self.INSERT_ICON_W / 2
        text_left = rect.left() + 8
        text_rect = QRectF(text_left, rect.top(), cx - half - 6 - text_left, rect.height())
        if text_rect.width() >= 24:
            painter.setPen(QColor(TEXT_PRIMARY))
            text = painter.fontMetrics().elidedText(
                title, Qt.TextElideMode.ElideRight, int(text_rect.width()),
            )
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter, text)
        if rect.width() < self.INSERT_ICON_W + 2:
            return
        pen = QPen(QColor(TEXT_PRIMARY), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for sign in (-1, 1):
            # Outer bar: the neighbouring clip. Arrow: pushed away from the slide.
            bar_x = cx + sign * half
            painter.drawLine(QPointF(bar_x, cy - 7), QPointF(bar_x, cy + 7))
            tip_x = cx + sign * (half - 3)
            painter.drawLine(QPointF(cx + sign * 5, cy), QPointF(tip_x, cy))
            painter.drawLine(QPointF(tip_x, cy), QPointF(tip_x - sign * 3, cy - 3))
            painter.drawLine(QPointF(tip_x, cy), QPointF(tip_x - sign * 3, cy + 3))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(TEXT_PRIMARY))
        painter.drawRoundedRect(QRectF(cx - 2.5, cy - 6, 5, 12), 1.5, 1.5)

    def _paint_slides_on_video_row(self, painter: QPainter, zoom: float) -> None:
        """Show what full slides do to the video: an inserted slide holds a
        dashed place in the video row; a cover slide hatches the footage it hides."""
        color = QColor(TIMELINE_SLIDES)
        bounds = painter.clipBoundingRect()
        for slide in self.project.slides:
            if slide.overlay:
                continue
            start = self._slide_preview_positions.get(slide.id, slide.start_time)
            end = start + slide_span(slide)
            rect = self._block_rect(start, end - start, 0, zoom)
            if not rect.intersects(bounds):
                continue
            if slide_is_inserted(slide):
                fill = QColor(color)
                fill.setAlpha(22)
                pen = QPen(color, 1.2)
                pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.setBrush(fill)
                painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 8, 8)
                continue
            for clip in self.project.clips:
                clip_start = self._clip_preview_positions.get(clip.id, clip.start_time)
                lo = max(start, clip_start)
                hi = min(end, clip_start + clip.display_duration)
                if hi - lo <= 1e-6:
                    continue
                rect = self._block_rect(lo, hi - lo, 0, zoom)
                hatch = QColor(color)
                hatch.setAlpha(150)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(hatch, Qt.BrushStyle.BDiagPattern))
                painter.drawRect(rect.adjusted(0, 2, 0, -2))

    def _annotation_timeline_duration(self, annotation, end_time: float | None = None) -> float:
        if end_time is None:
            end_time = project_end_time(self.project)
        remaining = max(0.1, end_time - annotation.frame_time)
        if annotation.ann_duration <= 0:
            return remaining
        return min(annotation.ann_duration, remaining)

    def _annotation_lanes(self) -> dict[str, int]:
        zoom = max(1.0, self.project.zoom)
        end_time = project_end_time(self.project)
        key = (zoom, end_time, tuple(
            (a.id, a.frame_time, a.ann_duration) for a in self.project.annotations
        ))
        if key == self._annotation_lanes_key:
            return self._annotation_lanes_value
        ends: list[float] = []
        assigned = {}
        for annotation in sorted(self.project.annotations, key=lambda a: (a.frame_time, a.id)):
            start = annotation.frame_time
            end = start + max(28 / zoom, self._annotation_timeline_duration(annotation, end_time))
            lane = next((i for i, lane_end in enumerate(ends) if start > lane_end), len(ends))
            if lane == len(ends):
                ends.append(end)
            else:
                ends[lane] = end
            assigned[annotation.id] = lane
        self._annotation_lanes_key = key
        self._annotation_lanes_value = assigned
        return assigned

    def _annotation_block_rect(self, annotation, zoom: float) -> QRectF:
        rect = self._block_rect(annotation.frame_time, self._annotation_timeline_duration(annotation), 3, zoom)
        rect.translate(0, self._annotation_lanes()[annotation.id] * self.TRACK_H)
        return rect

    def _annotation_block_rects(self, zoom: float) -> list[tuple]:
        """Every annotation's rect, with the end time, lanes and row top
        computed once instead of once per annotation."""
        end_time = project_end_time(self.project)
        lanes = self._annotation_lanes()
        row_top = self._track_y(3) + 6
        return [
            (annotation, QRectF(
                self.LABEL_W + annotation.frame_time * zoom,
                row_top + lanes[annotation.id] * self.TRACK_H,
                max(28.0, self._annotation_timeline_duration(annotation, end_time) * zoom),
                self.TRACK_H - 12,
            ))
            for annotation in self.project.annotations
        ]

    def _paint_annotation_blocks(self, painter: QPainter, zoom: float) -> None:
        bounds = painter.clipBoundingRect().adjusted(-1, -1, 1, 1)
        for annotation, rect in self._annotation_block_rects(zoom):
            if not rect.intersects(bounds):
                continue
            selected = self.selected_item == ("annotation", annotation.id)
            hovered = self._hover_item == ("annotation", annotation.id)
            name = annotation.label or annotation.type.replace("-", " ")
            if not annotation.visible:
                name = f"Hidden · {name}"
            suffix = "to end" if annotation.ann_duration <= 0 else f"{annotation.ann_duration:g}s"
            self._paint_block(
                painter, rect, f"{name} · {suffix}",
                ACCENT_EMERALD if annotation.visible else TEXT_MUTED, 36,
                selected=selected, hovered=hovered,
                label_rect=rect.adjusted(22, 0, -8, 0),
            )
            # The label's own drawing color, so the block matches the video.
            painter.setPen(QPen(QColor(BORDER_BRIGHT), 1))
            painter.setBrush(QColor(annotation.color))
            painter.drawEllipse(QPointF(rect.left() + 13, rect.center().y()), 4, 4)

    def _paint_markers(self, painter: QPainter, zoom: float) -> None:
        y_top = self._track_y(4)
        for marker in self.project.markers:
            x = self.LABEL_W + marker.time * zoom
            color = QColor(marker.color)
            if self._hover_item == ("marker", marker.id):
                color = color.lighter(115)
            if self.selected_item == ("marker", marker.id):
                color = color.lighter(112)
                painter.setPen(QPen(QColor(SELECTION_OUTLINE), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRectF(x - 3, y_top + 2, 19, 16))
            painter.setPen(QPen(color, 2))
            painter.drawLine(QPointF(x, y_top + 6), QPointF(x, y_top + self.TRACK_H - 5))
            painter.setBrush(color)
            painter.drawPolygon([
                QPointF(x, y_top + 5),
                QPointF(x + 12, y_top + 10),
                QPointF(x, y_top + 15),
            ])
            painter.setPen(QColor(TEXT_PRIMARY))
            painter.drawText(QRectF(x + 17, y_top + 1, 150, 18), Qt.AlignmentFlag.AlignVCenter, marker.label)

    def _paint_playhead(self, painter: QPainter, zoom: float) -> None:
        x = self.LABEL_W + self.project.current_time * zoom
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(PLAYHEAD), 1.5))
        painter.drawLine(QPointF(x, 8), QPointF(x, self.height()))
        head = QPen(QColor(PLAYHEAD), 2)
        head.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(head)
        painter.setBrush(QColor(PLAYHEAD))
        painter.drawPolygon([QPointF(x - 4.5, 2), QPointF(x + 4.5, 2), QPointF(x + 4.5, 8),
                             QPointF(x, 13), QPointF(x - 4.5, 8)])
        painter.restore()

    def _stop_scrub(self, *, cancelled: bool = True) -> None:
        self._scrub_timer.stop()
        was_scrubbing = self._scrubbing
        self._scrubbing = False
        self._scrub_x = None
        self._last_scrub_seek = None
        if was_scrubbing:
            self._filmstrip_key = None
            self._refresh_filmstrip()
            if cancelled:
                self.scrub_cancelled.emit()

    def _scrub_time(self, x: float) -> float:
        time_s = max(0.0, (x - self.LABEL_W) / max(1.0, self.project.zoom))
        return min(time_s, project_end_time(self.project))

    def _flush_scrub(self) -> None:
        if self._scrub_x is None:
            return
        time_s = self._scrub_time(self._scrub_x)
        self._scrub_x = None
        if self._last_scrub_seek != time_s:
            self._last_scrub_seek = time_s
            self.scrub_requested.emit(time_s)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)

        # A release can be lost (focus change mid-drag); do not lose its edit.
        self._drag = None
        self._trim_drag_origin = None
        self._report_drag_edit()
        self._stop_scrub()
        self._slide_drag_origin = None
        pos = event.position()
        if pos.x() < self.LABEL_W:
            return
        hit = self._hit_block(pos.x(), pos.y())
        if hit is not None:
            kind, item_id, offset = hit
            self._set_selection(("clip" if kind.startswith("clip") else kind, item_id))
            if kind == "annotation":
                self.seek_requested.emit(self._item_start_time(kind, item_id))
                self.item_activated.emit(kind, item_id)
                self.update()
                return
            origin_start = self._item_start_time(kind, item_id)
            self._drag = (kind, item_id, offset, origin_start)
            self._drag_start_state = self._drag_document_state()
            if kind == "clip":
                self._clip_press_position = QPointF(pos)
            if kind in ("clip-trim-start", "clip-trim-end"):
                clip = next(c for c in self.project.clips if c.id == item_id)
                self._trim_drag_origin = (clip, self.project.timeline_positions())
            pressed_slide = self._slide_by_id(item_id) if kind == "slide" else None
            if pressed_slide is not None and slide_is_inserted(pressed_slide):
                self._slide_drag_origin = (
                    item_id, self.project.timeline_positions(), list(self.project.clips),
                )
            if kind.startswith("clip") and self.project.active_clip_id != item_id:
                self.project.active_clip_id = item_id
                self.view_changed.emit()
            self.update()
            if kind in ("clip-trim-start", "clip-trim-end"):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            else:
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        marker = self._hit_marker(pos.x(), pos.y())
        if marker is not None:
            self._set_selection(("marker", marker.id))
            self.update()
            return
        if self.selected_item is not None:
            self._set_selection(None)
            self.update()
        self._scrubbing = True
        self._thumbnails.pause()
        self._scrub_x = pos.x()
        self._flush_scrub()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag is None and self._scrubbing:
            if event.buttons() & Qt.MouseButton.LeftButton:
                # Pointer events can arrive faster than the decoder can seek.
                # Keep only the newest position for the next preview.
                self._scrub_x = event.position().x()
                if not self._scrub_timer.isActive():
                    self._scrub_timer.start()
                return
            self._stop_scrub()
        if self._drag is None:
            self._update_hover(event.position())
            return super().mouseMoveEvent(event)
        kind, item_id, offset, origin_start = self._drag
        zoom = max(1.0, self.project.zoom)
        time_at = max(0.0, (event.position().x() - self.LABEL_W) / zoom)
        # Shift bypasses snapping for the duration of the drag.
        snap = not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        base_kind = "clip" if kind.startswith("clip") else kind
        # _snap_time re-arms this when the drag actually snaps this move.
        self._snap_indicator_time = None

        if kind == "clip":
            self._clip_pointer_global = event.globalPosition().toPoint()
            press = self._clip_press_position
            if self._clip_preview_start is not None or (
                press is not None
                and (event.position() - press).manhattanLength() >= QApplication.startDragDistance()
            ):
                self._update_clip_drag(event.position())
                self._clip_scroll_timer.start()
            self.update()
            self._update_trash_arm(self._clip_pointer_global)
            return
        elif self._trim_drag_origin is not None:
            clip, positions = self._trim_drag_origin
            self.project.restore_timeline_positions(positions)
            if snap:
                time_at = self._snap_time(time_at, base_kind, item_id)
            if kind == "clip-trim-start":
                self._apply_trim_start(clip, time_at)
            else:
                self._apply_trim_end(clip, time_at)
        elif kind == "audio":
            new_start = max(0.0, time_at - offset)
            for track in self.project.audio_tracks:
                if track.id == item_id:
                    if snap:
                        new_start = self._snap_time(
                            new_start, base_kind, item_id, duration=max(0.25, track.duration)
                        )
                    track.start_time = new_start
                    break
        elif kind == "slide" and self._slide_drag_origin is not None:
            # An inserted slide moves between clips, never into one: it takes
            # the clip edge nearest where its start is dropped, and the clips
            # part around it live.
            slide = self._slide_by_id(item_id)
            if slide is not None:
                # Read the pointer against the timeline as drawn now (slide in
                # its current slot), converted to the layout without the slide,
                # where the move works: what is drawn after the slide is
                # `span` later than it is there.
                aim = max(0.0, time_at - offset)
                slot = slide.start_time
                span = slide_span(slide)
                if aim >= slot + span:
                    aim -= span
                elif aim > slot:
                    aim = slot
                self._rewind_slide_drag()
                self.project.move_inserted_slide(slide, aim)
                self._snap_indicator_time = slide.start_time
        elif kind == "slide":
            new_start = max(0.0, time_at - offset)
            for slide in self.project.slides:
                if slide.id == item_id:
                    if snap:
                        new_start = self._snap_time(
                            new_start, base_kind, item_id, duration=max(0.25, slide.duration)
                        )
                    slide.start_time = new_start
                    break

        # Trim already rippled the other tracks. Compacting just the clips
        # here would close unrelated gaps and separate redactions from footage.
        self.project.duration = project_end_time(self.project)
        self.edit_preview_changed.emit()
        self.refresh_geometry()
        self.update()
        self._update_trash_arm(event.globalPosition().toPoint())

    def _update_clip_drag(self, pos: QPointF) -> None:
        _kind, item_id, _offset, _origin = self._drag
        pointer_time = (pos.x() - self.LABEL_W) / max(1.0, self.project.zoom)
        self._preview_clip_move(item_id, pointer_time)
        self.refresh_geometry()

    def _preview_clip_move(self, item_id: str, pointer_time: float) -> None:
        items = self.project.storyline_order()
        insert_at = self.project.storyline_insert_index(item_id, pointer_time, items=items)
        clips, slides = self.project.storyline_move_preview(item_id, insert_at, items=items)
        self._clip_preview_move = (item_id, insert_at)
        self._clip_preview_positions = clips
        self._slide_preview_positions = slides
        self._clip_preview_start = clips[item_id]
        self._snap_indicator_time = clips[item_id]

    def _commit_clip_move(self) -> None:
        """Drop the dragged clip in its previewed place. The model moves every
        storyline item and everything connected to it, so labels, markers,
        slides and short audio follow their clips."""
        if self._clip_preview_move is None:
            return
        self.project.reorder_storyline(*self._clip_preview_move)
        self.project.duration = project_end_time(self.project)

    def _autoscroll_clip_drag(self) -> None:
        if self._drag is None or self._clip_preview_start is None or self.scroll_area is None:
            return
        viewport = self.scroll_area.viewport()
        pointer = viewport.mapFromGlobal(self._clip_pointer_global)
        if self._over_trash or not 0 <= pointer.y() <= viewport.height():
            return
        margin = 36
        if pointer.x() < margin:
            delta = -min(24, max(1, (margin - pointer.x()) // 2))
        elif pointer.x() > viewport.width() - margin:
            delta = min(24, max(1, (pointer.x() - viewport.width() + margin) // 2))
        else:
            return
        bar = self.scroll_area.horizontalScrollBar()
        before = bar.value()
        bar.setValue(before + delta)
        if bar.value() != before:
            self._update_clip_drag(QPointF(self.mapFromGlobal(self._clip_pointer_global)))
            self.update()

    def _clear_clip_move(self) -> None:
        self._clip_scroll_timer.stop()
        self._clip_preview_start = None
        self._clip_preview_positions = {}
        self._slide_preview_positions = {}
        self._clip_preview_move = None
        self._clip_press_position = None
        self.refresh_geometry()

    def _point_over_trash(self, global_pt: QPoint) -> bool:
        target = self.trash_target
        if target is None or not target.isVisible():
            return False
        top_left = target.mapToGlobal(QPoint(0, 0))
        return QRect(top_left, target.size()).contains(global_pt)

    def _update_trash_arm(self, global_pt: QPoint) -> None:
        over = self._point_over_trash(global_pt)
        if over == self._over_trash:
            return
        self._over_trash = over
        if self.trash_target is not None:
            self.trash_target.set_armed(over)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._scrubbing and event.button() == Qt.MouseButton.LeftButton:
            position = self._scrub_time(event.position().x())
            self._stop_scrub(cancelled=False)
            self.scrub_finished.emit(position)
        drag = self._drag
        self._drag = None
        trim_origin = self._trim_drag_origin
        self._trim_drag_origin = None
        slide_origin = self._slide_drag_origin
        self._slide_drag_origin = None
        self._snap_indicator_time = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        dropped_on_trash = drag is not None and self._over_trash
        self._over_trash = False
        if self.trash_target is not None:
            self.trash_target.set_armed(False)
        if dropped_on_trash:
            # "Dump" the dragged item: delete it instead of committing the move.
            self._drag_start_state = None  # the delete below reports the edit
            if trim_origin is not None:
                # Delete the clip as it was at press, not the half-trimmed one.
                self.project.restore_timeline_positions(trim_origin[1])
            if slide_origin is not None:
                # Delete the slide from where it was, closing its own time.
                self._restore_slide_drag(slide_origin)
            base_kind = "clip" if drag[0].startswith("clip") else drag[0]
            self._set_selection((base_kind, drag[1]))
            self._delete_selected_item()
        elif drag is not None:
            if drag[0] == "clip":
                self._commit_clip_move()
            self.update()
            self._report_drag_edit()
        self._clear_clip_move()
        if trim_origin is not None:
            self.edit_preview_changed.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self._drag is None and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            if event.key() in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight):
                if not event.isAutoRepeat():
                    self._trim_at_playhead(event.key() == Qt.Key.Key_BracketLeft)
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self._select_adjacent(1 if event.key() == Qt.Key.Key_Down else -1)
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.selected_item:
                self.item_activated.emit(*self.selected_item)
                event.accept()
                return
        if event.key() == Qt.Key.Key_Escape and self._drag is not None:
            if self._trim_drag_origin is not None:
                self.project.restore_timeline_positions(self._trim_drag_origin[1])
                self._trim_drag_origin = None
            elif self._slide_drag_origin is not None:
                self._restore_slide_drag(self._slide_drag_origin)
                self._slide_drag_origin = None
            elif self._drag[0] == "clip":
                self._clear_clip_move()
            else:
                return super().keyPressEvent(event)
            self._drag = None
            self._drag_start_state = None
            self._snap_indicator_time = None
            self._over_trash = False
            if self.trash_target is not None:
                self.trash_target.set_armed(False)
            self.unsetCursor()
            self.project.duration = project_end_time(self.project)
            self.edit_preview_changed.emit()
            self.refresh_geometry()
            self.update()
            event.accept()
            return
        # Delete/Backspace removes the selected timeline item. Only fires when
        # the canvas itself has focus, so text fields are safe.
        if (
            event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
            and self.selected_item is not None
        ):
            self._delete_selected_item()
            event.accept()
            return
        super().keyPressEvent(event)

    def _delete_selected_item(self) -> None:
        if self._trim_drag_origin is not None:
            return  # A live trim owns the clip and downstream positions until release.
        if self._drag is not None and self._drag[0] == "clip":
            self._drag = None
            self._clear_clip_move()
        if self.selected_item is None:
            return
        kind, item_id = self.selected_item
        if kind == "clip":
            removed = next((c for c in self.project.clips if c.id == item_id), None)
            self.project.clips = [c for c in self.project.clips if c.id != item_id]
            if removed is not None:
                self.project.ripple_after(
                    removed.start_time + removed.display_duration,
                    -removed.display_duration,
                )
            if self.project.active_clip_id == item_id:
                self.project.active_clip_id = (
                    self.project.clips[0].id if self.project.clips else None
                )
        elif kind == "audio":
            self.project.audio_tracks = [
                t for t in self.project.audio_tracks if t.id != item_id
            ]
        elif kind == "slide":
            slide = self._slide_by_id(item_id)
            if slide is not None:
                self.project.remove_slide_gap(slide)
            self.project.slides = [s for s in self.project.slides if s.id != item_id]
        elif kind == "marker":
            self.project.markers = [m for m in self.project.markers if m.id != item_id]
        elif kind == "annotation":
            # Same effect as the Labels panel's delete: drop the annotation and
            # its selection. Mask files are left for the orphan cleanup, as there.
            self.project.annotations = [a for a in self.project.annotations if a.id != item_id]
            if self.project.selected_annotation_id == item_id:
                self.project.selected_annotation_id = None
        else:
            return
        self._set_selection(None)
        self.project.duration = project_end_time(self.project)
        self.refresh_geometry()
        self.update()
        self.project_changed.emit()

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover_item is not None:
            self._hover_item = None
            self.update()
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseDoubleClickEvent(event)
        self._drag = None  # cancel drag started by the preceding mousePressEvent
        self._trim_drag_origin = None
        pos = event.position()
        if pos.x() < self.LABEL_W:
            return
        hit = self._hit_block(pos.x(), pos.y())
        if hit is not None:
            kind, item_id, _ = hit
            base_kind = "clip" if kind.startswith("clip") else kind
            self.item_activated.emit(base_kind, item_id)
            return
        marker = self._hit_marker(pos.x(), pos.y())
        if marker is not None:
            # Premiere convention: double-click edits the marker. Seeking to it
            # is still available by clicking the ruler at the marker position.
            self._edit_marker(marker)

    def _hit_marker(self, x: float, y: float) -> TimelineMarker | None:
        zoom = max(1.0, self.project.zoom)
        y_top = self._track_y(4)
        if not (y_top <= y <= y_top + self.TRACK_H):
            return None
        for marker in self.project.markers:
            mx = self.LABEL_W + marker.time * zoom
            if abs(x - mx) <= self.MARKER_HIT_PX:
                return marker
        return None

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        pos = event.pos()
        marker = self._hit_marker(pos.x(), pos.y())
        if marker is not None:
            menu = QMenu(self)
            edit_action = menu.addAction("Edit Marker…")
            delete_action = menu.addAction("Delete Marker")
            menu.addSeparator()
            delete_all_action = menu.addAction("Delete All Markers")
            chosen = menu.exec(event.globalPos())
            if chosen == edit_action:
                self._edit_marker(marker)
            elif chosen == delete_action:
                self._delete_marker(marker)
            elif chosen == delete_all_action:
                self._delete_all_markers()
            return
        hit = self._hit_block(pos.x(), pos.y())
        if hit is not None:
            base_kind = "clip" if hit[0].startswith("clip") else hit[0]
            item_id = hit[1]
            menu = QMenu(self)
            rename_action = None
            trim_actions = {}
            speed_actions = {}
            clip = None
            if base_kind == "clip":
                clip = next((c for c in self.project.clips if c.id == item_id), None)
                if clip is None:
                    return
                rename_action = menu.addAction("Rename Clip…")
                for start, label in ((True, "Trim Start to Playhead\t["), (False, "Trim End to Playhead\t]")):
                    action = menu.addAction(label)
                    action.setEnabled(self._trim_target(start) is clip)
                    trim_actions[action] = start
                if clip.media_type == "video":
                    speed_menu = menu.addMenu("Clip Speed")
                    for speed in CLIP_SPEEDS:
                        action = speed_menu.addAction("1× (Normal)" if speed == 1.0 else f"{speed:g}×")
                        action.setCheckable(True)
                        action.setChecked(speed == clip.effective_speed)
                        speed_actions[action] = speed
                menu.addSeparator()
                delete_action = menu.addAction("Delete Clip")
            elif base_kind == "audio":
                delete_action = menu.addAction("Delete Audio Track")
            elif base_kind == "slide":
                delete_action = menu.addAction("Delete Slide")
            else:
                return
            # Select the item so the deletion (and the floating trash button)
            # target what the user right-clicked.
            self._set_selection((base_kind, item_id))
            self.update()
            chosen = menu.exec(event.globalPos())
            if rename_action is not None and chosen == rename_action:
                self._rename_clip(clip)
            elif chosen in trim_actions:
                self._trim_at_playhead(trim_actions[chosen], clip)
            elif chosen in speed_actions and self.project.set_clip_speed(clip, speed_actions[chosen]):
                self.project.duration = project_end_time(self.project)
                self.refresh_geometry()
                self.update()
                self.project_changed.emit()
            elif chosen == delete_action:
                self._delete_selected_item()

    def _edit_marker(self, marker: TimelineMarker) -> None:
        label, ok = QInputDialog.getText(self, "Edit Marker", "Marker label:", text=marker.label)
        if not ok or not label.strip():
            return
        if label.strip() == marker.label:
            return
        marker.label = label.strip()
        self.update()
        self.project_changed.emit()

    def _delete_marker(self, marker: TimelineMarker) -> None:
        self.project.markers = [m for m in self.project.markers if m.id != marker.id]
        self._prune_selection()
        self.update()
        self.project_changed.emit()

    def _delete_all_markers(self) -> None:
        if not self.project.markers:
            return
        reply = QMessageBox.question(
            self,
            "Delete All Markers",
            f"Delete all {len(self.project.markers)} markers?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.project.markers = []
        self._prune_selection()
        self.update()
        self.project_changed.emit()

    def _rename_clip(self, clip: VideoClip) -> None:
        name, ok = QInputDialog.getText(self, "Rename Clip", "Clip name:", text=clip.name)
        if not ok or not name.strip():
            return
        if name.strip() == clip.name:
            return
        clip.name = name.strip()
        self.update()
        self.project_changed.emit()

    def _snap_time(self, t: float, exclude_kind: str, exclude_id: str, *, duration: float = 0.0) -> float:
        """Snap a block's start or end to a target within SNAP_PX pixels.

        Targets: t=0, the playhead, clip/slide/audio edges, and marker times —
        excluding the dragged item itself. Pixel-space threshold so snapping
        does not fight fine adjustments at high zoom.
        """
        if not self.snap_enabled:
            return t
        threshold = self.SNAP_PX / max(1.0, self.project.zoom)
        targets: list[float] = [0.0, self.project.current_time]
        for clip in self.project.clips:
            if exclude_kind == "clip" and clip.id == exclude_id:
                continue
            targets.append(clip.start_time)
            targets.append(clip.start_time + clip.display_duration)
        for track in self.project.audio_tracks:
            if exclude_kind == "audio" and track.id == exclude_id:
                continue
            targets.append(track.start_time)
            targets.append(track.start_time + max(0.1, track.duration))
        for slide in self.project.slides:
            if exclude_kind == "slide" and slide.id == exclude_id:
                continue
            targets.append(slide.start_time)
            targets.append(slide.start_time + max(0.25, slide.duration))
        targets.extend(marker.time for marker in self.project.markers)
        if duration:
            candidates = ((target - edge, target) for target in targets for edge in (0.0, duration)
                          if target - edge >= 0)
            best, guide = min(candidates, key=lambda candidate: abs(candidate[0] - t))
        else:
            best = guide = min(targets, key=lambda target: abs(target - t))
        if abs(best - t) <= threshold:
            # Either edge can snap; the guide marks the edge that engaged.
            self._snap_indicator_time = guide
            return best
        return t

    def _update_hover(self, pos: QPointF) -> None:
        """Resize cursor on trim handles + hover highlight on blocks/markers."""
        hit = self._hit_block(pos.x(), pos.y())
        if hit is not None and hit[0] in ("clip-trim-start", "clip-trim-end"):
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        hover: tuple[str, str] | None = None
        if hit is not None:
            hover = ("clip" if hit[0].startswith("clip") else hit[0], hit[1])
        else:
            marker = self._hit_marker(pos.x(), pos.y())
            if marker is not None:
                hover = ("marker", marker.id)
        if hover != self._hover_item:
            tooltip = ""
            if hover is not None and hover[0] == "clip":
                clip = next(c for c in self.project.clips if c.id == hover[1])
                tooltip = f"{clip.name} · {clip.display_duration:g}s"
                if clip.effective_speed != 1.0:
                    tooltip += f" · {clip.effective_speed:g}× speed"
            if hover is not None and hover[0] == "slide":
                slide = self._slide_by_id(hover[1])
                if slide is not None:
                    if slide.overlay:
                        effect = "Overlay: drawn over the video"
                    elif slide_is_inserted(slide):
                        effect = "Inserted: the video after it plays later"
                    else:
                        effect = "Covers the video under it (hatched)"
                    tooltip = f"{slide.title or '(untitled slide)'} · {slide.duration:g}s\n{effect}"
            if hover is not None and hover[0] == "annotation":
                annotation = next(a for a in self.project.annotations if a.id == hover[1])
                end = annotation.frame_time + self._annotation_timeline_duration(annotation)
                state = "Visible" if annotation.visible else "Hidden"
                tooltip = f"{annotation.label or annotation.type} · {state}\n{fmt_time(annotation.frame_time)} – {fmt_time(end)}"
            self.setToolTip(tooltip)
            self._hover_item = hover
            self.update()

    def _item_start_time(self, kind: str, item_id: str) -> float:
        if kind.startswith("clip"):
            for clip in self.project.clips:
                if clip.id == item_id:
                    return clip.start_time
        if kind == "audio":
            for track in self.project.audio_tracks:
                if track.id == item_id:
                    return track.start_time
        if kind == "slide":
            for slide in self.project.slides:
                if slide.id == item_id:
                    return slide.start_time
        if kind == "annotation":
            for annotation in self.project.annotations:
                if annotation.id == item_id:
                    return annotation.frame_time
        return 0.0

    def _drag_document_state(self) -> tuple[list[str], list[float]]:
        """Everything a timeline drag can change: clip order and every
        timeline position."""
        times: list[float] = []
        for _item, values in self.project.timeline_positions():
            for value in values.values():
                if isinstance(value, list):
                    times.extend(float(item) for item in value)
                else:
                    times.append(float(value))
        return [clip.id for clip in self.project.clips], times

    def _report_drag_edit(self) -> None:
        """Emit project_changed if the document changed since the last press.
        A click, or a drag that ended where it began, is not an edit."""
        start, self._drag_start_state = self._drag_start_state, None
        if start is None:
            return
        ids, times = self._drag_document_state()
        if (
            ids != start[0]
            or len(times) != len(start[1])
            # Pixel round trips leave float noise far below one frame.
            or any(abs(now - before) > 1e-9 for now, before in zip(times, start[1]))
        ):
            self.project_changed.emit()

    def _slide_by_id(self, slide_id: str) -> Slide | None:
        return next((s for s in self.project.slides if s.id == slide_id), None)

    def _restore_slide_drag(self, origin: tuple[str, list, list]) -> None:
        slide_id, positions, clips = origin
        self.project.clips = list(clips)
        self.project.restore_timeline_positions(positions)
        slide = self._slide_by_id(slide_id)
        if slide is not None:
            slide.insert = True

    def _rewind_slide_drag(self) -> None:
        if self._slide_drag_origin is not None:
            self._restore_slide_drag(self._slide_drag_origin)

    def _trim_target(self, start: bool) -> VideoClip | None:
        if self._drag is not None or self._scrubbing:
            return None
        t = self.project.current_time
        for clip in self.project.clips:
            end = clip.start_time + clip.display_duration
            if clip.start_time + 1e-9 < t < end - 1e-9:
                remaining = end - t if start else t - clip.start_time
                return clip if remaining >= MIN_SPLIT else None
        return None

    def _trim_at_playhead(self, start: bool, expected: VideoClip | None = None) -> None:
        clip = self._trim_target(start)
        if clip is None or (expected is not None and clip is not expected):
            return
        if start:
            self._apply_trim_start(clip, self.project.current_time)
            self.project.current_time = clip.start_time
        else:
            self._apply_trim_end(clip, self.project.current_time)
        self.project.active_clip_id = clip.id
        self._set_selection(("clip", clip.id))
        self.project.duration = project_end_time(self.project)
        self.refresh_geometry()
        if self.scroll_area is not None:
            x = self.LABEL_W + self.project.current_time * max(1.0, self.project.zoom)
            self.scroll_area.ensureVisible(round(min(self.width(), x)), self.RULER_H + self.VIDEO_TRACK_H // 2)
        self.update()
        self.project_changed.emit()

    def _apply_trim_start(self, clip, time_at: float) -> None:
        old_duration = clip.display_duration
        min_duration = min(MIN_SPLIT, old_duration)
        timeline_start, trim_start = clip.start_time, clip.trim_start
        max_start = clip.trim_end - min_duration * clip.effective_speed
        new_trim_start = clip.source_time_at(max(0.0, time_at))
        new_trim_start = max(
            clip.effective_source_in_limit,
            min(new_trim_start, max_start),
        )
        clip.trim_start = new_trim_start
        clip.start_time = timeline_start
        duration_delta = clip.display_duration - old_duration
        if duration_delta < 0:
            anchor = timeline_start + (new_trim_start - trim_start) / clip.effective_speed
        else:
            anchor = timeline_start
        self.project.ripple_after(anchor, duration_delta, excluded_clip_id=clip.id)

    def _apply_trim_end(self, clip, time_at: float) -> None:
        old_duration = clip.display_duration
        old_end = clip.start_time + old_duration
        time_at = max(clip.start_time + min(MIN_SPLIT, old_duration), time_at)
        clip.trim_end = min(clip.effective_source_out_limit, clip.source_time_at(time_at))
        self.project.ripple_after(
            old_end,
            clip.display_duration - old_duration,
            excluded_clip_id=clip.id,
        )

    def _hit_block(self, x: float, y: float) -> tuple[str, str, float] | None:
        zoom = max(1.0, self.project.zoom)
        h = self.HANDLE_PX
        for clip in self.project.clips:
            rect = self._block_rect(clip.start_time, clip.display_duration, 0, zoom)
            if not rect.contains(x, y):
                continue
            if rect.width() > h * 3 and x <= rect.left() + h:
                return "clip-trim-start", clip.id, 0.0
            if rect.width() > h * 3 and x >= rect.right() - h:
                return "clip-trim-end", clip.id, 0.0
            return "clip", clip.id, (x - rect.left()) / zoom
        for track in self.project.audio_tracks:
            rect = self._block_rect(track.start_time, max(0.25, track.duration), 1, zoom)
            if rect.contains(x, y):
                return "audio", track.id, (x - rect.left()) / zoom
        for slide in self.project.slides:
            rect = self._slide_block_rect(slide, zoom)
            if rect.contains(x, y):
                return "slide", slide.id, (x - rect.left()) / zoom
        for annotation, rect in self._annotation_block_rects(zoom):
            if rect.contains(x, y):
                return "annotation", annotation.id, (x - rect.left()) / zoom
        return None


class TrashDropTarget(QPushButton):
    """Floating round red delete button over the timeline. Appears only when a
    timeline item is selected. Click it to delete the selection, or drag a clip
    onto it and release to "dump" (delete) it — it brightens and glows while a
    drag hovers it."""

    SIZE = 46

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(
            "Delete the selected timeline item.\n"
            "Tip: drag a clip onto this and release to remove it."
        )
        self._armed = False
        self._glow = QGraphicsDropShadowEffect(self)
        self._glow.setOffset(0, 0)
        self.setGraphicsEffect(self._glow)
        self.hide()
        self.setAccessibleName("Delete the selected timeline item")
        self.restyle()

    def restyle(self) -> None:
        """Use the current theme's colors."""
        self.setText("🗑")
        styles.set_symbol(self, "trash", icon_only=True, color=ACCENT_RED)
        self.setIconSize(QSize(20, 20))
        self._apply_style()

    def set_armed(self, armed: bool) -> None:
        if armed == self._armed:
            return
        self._armed = armed
        self._apply_style()

    def _apply_style(self) -> None:
        radius = self.SIZE // 2
        if self._armed:
            background = _hex_to_rgba(ACCENT_RED, 0.30)
            border = ACCENT_RED
            self._glow.setColor(QColor(ACCENT_RED))
            self._glow.setBlurRadius(28)
        else:
            background = BG_CARD
            border = _hex_to_rgba(ACCENT_RED, 0.55)
            self._glow.setColor(QColor(0, 0, 0, 130))
            self._glow.setBlurRadius(10)
        self.setStyleSheet(
            f"QPushButton {{ background: {background}; border: 2px solid {border};"
            f" border-radius: {radius}px; padding: 0; color: {ACCENT_RED}; font-size: 20px; }}"
            f"QPushButton:hover {{ border-color: {ACCENT_RED}; }}"
        )


class TimelineScrollArea(QScrollArea):
    def wheelEvent(self, event) -> None:  # noqa: N802
        # Wheel and two-finger gestures pan time; Shift reaches stacked lanes.
        vertical = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        bar = self.verticalScrollBar() if vertical else self.horizontalScrollBar()
        pixels = event.pixelDelta()
        angle = event.angleDelta()
        delta = pixels.y() if vertical else (pixels.x() or pixels.y())
        if pixels.isNull():
            steps = angle.y() if vertical else (angle.x() or angle.y())
            delta = steps / 120 * bar.singleStep() * QApplication.wheelScrollLines()
        bar.setValue(bar.value() - round(delta))
        event.accept()


class RichTimelineWidget(QWidget):
    seek_requested = Signal(float)
    scrub_requested = Signal(float)
    scrub_finished = Signal(float)
    scrub_cancelled = Signal()
    project_changed = Signal()
    # Zoom or the active clip changed: saved with the project, not an edit.
    view_changed = Signal()
    item_activated = Signal(str, str)  # (kind, item_id)

    def __init__(self, project: ProjectState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("timeline")
        self.project = project
        self.time_label = QLabel("0:00.0")
        self.time_label.setProperty("role", "timecode")

        zoom_in = QPushButton("+")
        zoom_out = QPushButton("-")
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(2, 300)
        self.zoom_slider.setMinimumWidth(72)
        self.zoom_slider.setMaximumWidth(160)
        self.zoom_slider.setValue(int(project.zoom))
        self.fit_btn = QPushButton("Fit")
        self.fit_btn.setToolTip("Zoom so the whole timeline fits (Shift+Z). Press again to go back.")
        self.snap_btn = QPushButton("Snap")
        self.snap_btn.setProperty("role", "panelTab")
        self.snap_btn.setCheckable(True)
        self.snap_btn.setChecked(True)
        self.snap_btn.setToolTip(
            "Snap dragged blocks to the playhead, block edges, and markers "
            "(hold Shift while dragging to bypass)."
        )
        self._pre_fit_state: tuple[float, int] | None = None
        self.marker_btn = QPushButton("Mark")
        self.cut_btn = QPushButton("Split Clip")
        self.cut_btn.setToolTip("Split the clip at the playhead (Command-B on macOS).")
        for button in (self.fit_btn, self.marker_btn, self.cut_btn, zoom_in, zoom_out):
            button.setProperty("role", "quietAction")
        for button, symbol, tip in (
            (zoom_out, "minus.magnifyingglass", "Zoom out"), (zoom_in, "plus.magnifyingglass", "Zoom in"),
        ):
            button.setToolTip(tip)
            styles.set_symbol(button, symbol, icon_only=True)
        styles.set_symbol(self.marker_btn, "flag")
        styles.set_symbol(self.cut_btn, "scissors")

        # Active-clip transition spinners.
        self.fade_in_input = QDoubleSpinBox()
        self.fade_in_input.setRange(0.0, 5.0)
        self.fade_in_input.setSingleStep(0.25)
        self.fade_in_input.setSuffix(" s")
        self.fade_in_input.setToolTip("Fade-in duration on the active clip (0 = none).")
        self.fade_out_input = QDoubleSpinBox()
        self.fade_out_input.setRange(0.0, 5.0)
        self.fade_out_input.setSingleStep(0.25)
        self.fade_out_input.setSuffix(" s")
        self.fade_out_input.setToolTip("Fade-out duration on the active clip (0 = none).")
        self.fade_in_input.valueChanged.connect(lambda v: self._set_fade("in", v))
        self.fade_out_input.valueChanged.connect(lambda v: self._set_fade("out", v))

        self.fade_color_combo = QComboBox()
        self.fade_color_combo.setToolTip("Color the active clip fades to / from.")
        for label, value in [("Black", "#000000"), ("White", "#ffffff")]:
            self.fade_color_combo.addItem(label, value)
        self.fade_color_combo.currentIndexChanged.connect(self._fade_color_changed)

        zoom_in.clicked.connect(lambda: self._set_zoom(self.project.zoom * 1.25))
        zoom_out.clicked.connect(lambda: self._set_zoom(self.project.zoom * 0.8))
        self.zoom_slider.valueChanged.connect(lambda value: self._set_zoom(float(value)))
        self.fit_btn.clicked.connect(self._zoom_to_fit)
        self._fit_shortcut = QShortcut(QKeySequence("Shift+Z"), self)
        self._fit_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._fit_shortcut.activated.connect(self._zoom_to_fit)
        self.snap_btn.toggled.connect(self._snap_toggled)
        self.marker_btn.clicked.connect(self._add_marker)
        self.cut_btn.clicked.connect(self._cut_active_clip)

        toolbar_widget = QWidget()
        toolbar_widget.setObjectName("timelineToolbar")
        toolbar = QHBoxLayout(toolbar_widget)
        toolbar.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        toolbar.setContentsMargins(10, 6, 10, 6)
        toolbar.setSpacing(8)
        self.toolbar_title = QLabel("Timeline")
        self.toolbar_title.setProperty("role", "title")
        toolbar.addWidget(self.toolbar_title)
        toolbar.addWidget(self.time_label)
        toolbar.addSpacing(8)
        zoom_label = QLabel("Zoom")
        zoom_label.setProperty("role", "muted")
        # The magnifier symbols say it already; keep the word beside plain + and -.
        zoom_label.setVisible(bool(zoom_in.text()))
        toolbar.addWidget(zoom_label)
        toolbar.addWidget(zoom_out)
        toolbar.addWidget(self.zoom_slider, 1)
        toolbar.addWidget(zoom_in)
        toolbar.addWidget(self.fit_btn)
        toolbar.addWidget(self.snap_btn)
        sep = QFrame()
        sep.setFixedSize(1, 18)
        sep.setProperty("role", "headerDivider")
        toolbar.addSpacing(8)
        toolbar.addWidget(sep)
        toolbar.addSpacing(8)
        toolbar.addWidget(self.marker_btn)
        toolbar.addWidget(self.cut_btn)
        self.fades_btn = QPushButton("Fades")
        fade_menu = QMenu(self.fades_btn)
        fade_panel = QWidget()
        fades = QFormLayout(fade_panel)
        fades.addRow("Fade in", self.fade_in_input)
        fades.addRow("Fade out", self.fade_out_input)
        fades.addRow("Color", self.fade_color_combo)
        fade_action = QWidgetAction(fade_menu)
        fade_action.setDefaultWidget(fade_panel)
        fade_menu.addAction(fade_action)
        self.fades_btn.setMenu(fade_menu)
        toolbar.addWidget(self.fades_btn)
        toolbar.addStretch(0)

        self.toolbar_scroll = QScrollArea()
        self.toolbar_scroll.setWidget(toolbar_widget)
        self.toolbar_scroll.setWidgetResizable(True)
        self.toolbar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.toolbar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.toolbar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        toolbar_height = toolbar_widget.sizeHint().height()
        toolbar_bar = self.toolbar_scroll.horizontalScrollBar()
        self.toolbar_scroll.setFixedHeight(toolbar_height)
        toolbar_bar.rangeChanged.connect(
            lambda low, high: self.toolbar_scroll.setFixedHeight(
                toolbar_height + (toolbar_bar.sizeHint().height() if high > low else 0)
            )
        )

        self.canvas = TimelineCanvas(project)
        self.canvas.seek_requested.connect(self.seek_requested)
        self.canvas.scrub_requested.connect(self.scrub_requested)
        self.canvas.scrub_finished.connect(self.scrub_finished)
        self.canvas.scrub_cancelled.connect(self.scrub_cancelled)
        self.canvas.project_changed.connect(self.project_changed)
        self.canvas.view_changed.connect(self.view_changed)
        self.canvas.edit_preview_changed.connect(self._refresh_time_label)
        self.canvas.item_activated.connect(self.item_activated)

        self.scroll = TimelineScrollArea()
        self.canvas.scroll_area = self.scroll
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setToolTip("Scroll to move through time. Shift-scroll to reach stacked label rows.")
        self.scroll.setWidget(self.canvas)
        # Fill the viewport even when the project fits in a fraction of its width.
        self.scroll.setWidgetResizable(True)
        self.scroll.horizontalScrollBar().valueChanged.connect(self._scroll_changed)
        self.scroll.verticalScrollBar().valueChanged.connect(self.canvas._on_filmstrip_vertical_scroll)

        # Floating delete target, overlaid on the scroll viewport (so it stays
        # put as the timeline scrolls). Shown only while something is selected.
        self.trash = TrashDropTarget(self)
        self.trash.clicked.connect(self._delete_selection)
        self.canvas.trash_target = self.trash
        self.canvas.selection_changed.connect(self._on_selection_changed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.toolbar_scroll)
        layout.addWidget(self.scroll, 1)
        self._height_timer = QTimer(self)
        self._height_timer.setSingleShot(True)
        self._height_timer.setInterval(0)
        self._height_timer.timeout.connect(self._update_height_limit)
        toolbar_bar.rangeChanged.connect(
            lambda _low, _high: self._height_timer.start()
        )
        self.scroll.horizontalScrollBar().rangeChanged.connect(
            lambda _low, _high: self._height_timer.start()
        )
        self.refresh()

    def set_compact_toolbar(self, compact: bool) -> None:
        if self.toolbar_title.isHidden() == compact:
            return
        self.toolbar_title.setVisible(not compact)
        self.toolbar_scroll.widget().layout().setSpacing(3 if compact else 8)

    def _delete_selection(self) -> None:
        self.canvas._delete_selected_item()

    def _on_selection_changed(self, has_selection: bool) -> None:
        self.trash.setVisible(has_selection)
        if has_selection:
            self._position_trash()
            self.trash.raise_()

    def _position_trash(self) -> None:
        # Bottom-right of the timeline scroll area, clear of the scrollbar.
        geo = self.scroll.geometry()
        margin = 14
        x = geo.right() - self.trash.width() - margin
        scrollbar = self.scroll.horizontalScrollBar().sizeHint().height()
        y = geo.bottom() - self.trash.height() - margin - scrollbar
        self.trash.move(max(geo.left(), x), max(geo.top(), y))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.trash.isVisible():
            self._position_trash()

    def set_project(self, project: ProjectState) -> None:
        self.project = project
        self.canvas.set_project(project)
        self.refresh()

    def refresh(self) -> None:
        self.project.duration = project_end_time(self.project)
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(int(max(2.0, min(300.0, self.project.zoom))))
        self.zoom_slider.blockSignals(False)
        self._refresh_time_label()
        self.canvas.refresh_geometry()
        self.canvas.update()
        self._update_height_limit()
        if getattr(self, "trash", None) is not None and self.trash.isVisible():
            self._position_trash()

        clip = self.project.active_clip
        self.fades_btn.setEnabled(clip is not None)
        for spin, value in (
            (self.fade_in_input, clip.fade_in if clip else 0.0),
            (self.fade_out_input, clip.fade_out if clip else 0.0),
        ):
            spin.blockSignals(True)
            spin.setEnabled(clip is not None)
            spin.setValue(float(value))
            spin.blockSignals(False)

        self.fade_color_combo.blockSignals(True)
        self.fade_color_combo.setEnabled(clip is not None)
        if clip is not None:
            idx = self.fade_color_combo.findData(
                (clip.fade_color or "#000000").lower(),
            )
            if idx < 0 and (clip.fade_color or "").lower() == "#ffffff":
                idx = self.fade_color_combo.findData("#ffffff")
            self.fade_color_combo.setCurrentIndex(max(0, idx))
        self.fade_color_combo.blockSignals(False)

    def refresh_playhead(self, previous_time: float) -> None:
        self._refresh_time_label()
        zoom = max(1.0, self.project.zoom)
        # Invalidate both the previous and current playhead strips. The rest of
        # the timeline geometry and controls are unchanged.
        for time_s in (previous_time, self.project.current_time):
            x = self.canvas.LABEL_W + time_s * zoom
            if -9 < x < self.canvas.width() + 7:
                self.canvas.update(math.floor(x) - 7, 0, 16, self.canvas.height())

    def _refresh_time_label(self) -> None:
        if self.canvas._trim_drag_origin is not None:
            clip, _ = self.canvas._trim_drag_origin
            if self.canvas._drag[0] == "clip-trim-start":
                label = f"Start {clip.trim_start:.3f} s"
            else:
                label = f"End {clip.trim_end:.3f} s"
        else:
            label = f"{fmt_time(self.project.current_time)} / {fmt_time(self.project.duration)}"
        if self.time_label.text() != label:
            self.time_label.setText(label)

    def _update_height_limit(self) -> None:
        # Fit the actual tracks and the current transport bar. Excess window
        # height goes back to the preview, rather than an empty area below tracks.
        bar = self.scroll.horizontalScrollBar()
        scrollbar_height = bar.sizeHint().height() if bar.maximum() > bar.minimum() else 0
        header_height = self.layout().itemAt(0).sizeHint().height()
        header_growth = header_height - getattr(self, "_transport_height", header_height)
        self._transport_height = header_height
        height_limit = (self.canvas.minimumHeight() + 2 * self.scroll.frameWidth()
                        + scrollbar_height + header_height)
        parent = self.parentWidget()
        # A newly visible toolbar scrollbar should not steal track space from
        # an already fitted pane. Preserve a user's deliberately shorter pane.
        fitted_sizes = None
        height_change = 0
        if (isinstance(parent, QSplitter)
                and parent.orientation() == Qt.Orientation.Vertical
                and parent.indexOf(self) == 1):
            if header_growth > 0 and self.height() == self.maximumHeight():
                height_change = header_growth
            elif self.height() > height_limit:
                height_change = height_limit - self.height()
            if height_change:
                fitted_sizes = parent.sizes()
        self.setMaximumHeight(height_limit)
        if fitted_sizes is not None:
            fitted_sizes[0] = max(0, fitted_sizes[0] - height_change)
            fitted_sizes[1] += height_change
            parent.setSizes(fitted_sizes)

    def _set_fade(self, side: str, value: float) -> None:
        clip = self.project.active_clip
        if clip is None:
            return
        if side == "in":
            clip.fade_in = max(0.0, float(value))
        else:
            clip.fade_out = max(0.0, float(value))
        self.project_changed.emit()
        self.canvas.update()

    def _fade_color_changed(self, _idx: int) -> None:
        clip = self.project.active_clip
        if clip is None:
            return
        clip.fade_color = self.fade_color_combo.currentData() or "#000000"
        self.project_changed.emit()
        self.canvas.update()

    def _set_zoom(self, value: float) -> None:
        self.project.zoom = max(2.0, min(300.0, value))
        self.view_changed.emit()
        self.refresh()

    def _snap_toggled(self, checked: bool) -> None:
        self.canvas.snap_enabled = bool(checked)

    def _zoom_to_fit(self) -> None:
        viewport_width = self.scroll.viewport().width()
        fit_zoom = (viewport_width - TimelineCanvas.LABEL_W - 24) / max(
            0.5, project_end_time(self.project)
        )
        fit_zoom = max(2.0, min(300.0, fit_zoom))
        if self._pre_fit_state is not None and abs(self.project.zoom - fit_zoom) < 0.5:
            # Already at fit: toggle back to the zoom/scroll from before fitting.
            zoom, scroll_value = self._pre_fit_state
            self._pre_fit_state = None
            self._set_zoom(zoom)
            self.scroll.horizontalScrollBar().setValue(scroll_value)
            return
        self._pre_fit_state = (self.project.zoom, self.scroll.horizontalScrollBar().value())
        self._set_zoom(fit_zoom)
        self.scroll.horizontalScrollBar().setValue(0)

    def _scroll_changed(self, value: int) -> None:
        self.project.scroll_left = float(value)

    def _add_marker(self) -> None:
        label, ok = QInputDialog.getText(self, "Add Marker", "Marker label:", text="Key moment")
        if not ok or not label.strip():
            return
        self.project.markers.append(
            TimelineMarker(
                id=new_id(),
                time=self.project.current_time,
                label=label.strip(),
                color=ACCENT_AMBER,
            )
        )
        self.project.duration = project_end_time(self.project)
        self.project_changed.emit()
        self.refresh()

    def _cut_active_clip(self) -> None:
        if self.canvas._trim_drag_origin is not None:
            return
        # Find the clip the playhead is actually over (not just the active one).
        playhead = self.project.current_time
        target = next(
            (c for c in self.project.clips
             if c.start_time < playhead < c.start_time + c.display_duration),
            None,
        )
        if target is None:
            return

        original_trim_end = target.trim_end
        original_source_out_limit = target.source_out_limit
        split_trim = target.source_time_at(playhead)

        # Need at least a tiny sliver on each side for a meaningful split.
        if playhead - target.start_time < MIN_SPLIT:
            return
        if target.start_time + target.display_duration - playhead < MIN_SPLIT:
            return

        # Trim the first piece. Its fade-out moves to the new right piece, since
        # the cut point is no longer the end of the source material.
        target.trim_end = split_trim
        target.source_out_limit = split_trim
        right_fade_out = target.fade_out
        target.fade_out = 0.0

        while target.name.endswith(" (cont.)"):
            target.name = target.name.removesuffix(" (cont.)")

        # Build the second piece, referencing the same source media. media_type
        # must carry over or a cut image clip turns into an unloadable "video".
        right = VideoClip(
            id=new_id(),
            path=target.path,
            name=target.name,
            duration=target.duration,
            start_time=playhead,
            trim_start=split_trim,
            trim_end=original_trim_end,
            source_in_limit=split_trim,
            source_out_limit=original_source_out_limit,
            width=target.width,
            height=target.height,
            thumbnail_path=target.thumbnail_path,
            media_type=target.media_type,
            fade_in=0.0,
            fade_out=right_fade_out,
            fade_color=target.fade_color,
            speed=target.speed,
        )
        idx = self.project.clips.index(target)
        self.project.clips.insert(idx + 1, right)

        self.project.duration = project_end_time(self.project)
        self.project_changed.emit()
        self.refresh()


class SlidePreview(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.slide: Slide | None = None
        self._image: tuple[tuple[str, int, int], QPixmap] | None = None  # last picture decoded
        self.setMinimumHeight(120)

    def set_slide(self, slide: Slide | None) -> None:
        self.slide = slide
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(6, 6, self.width() - 12, self.height() - 12)
        if self.slide is None:
            painter.fillRect(rect, QColor(BG_CARD))
            painter.setPen(QColor(TEXT_MUTED))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "No slide selected")
            return
        painter.setPen(QPen(QColor(BORDER_BRIGHT), 1))
        if getattr(self.slide, "overlay", False):
            # Render a checker pattern to indicate transparency.
            painter.setBrush(QColor(BG_CARD))
            painter.drawRoundedRect(rect, 12, 12)
            painter.setPen(QColor(TEXT_MUTED))
            painter.drawText(
                rect.adjusted(0, 0, 0, -rect.height() + 18),
                Qt.AlignmentFlag.AlignCenter,
                "(overlay — drawn over underlying clip)",
            )
        else:
            painter.setBrush(QColor(self.slide.background))
            painter.drawRoundedRect(rect, 12, 12)
        image_path = getattr(self.slide, "image_path", None)
        if image_path:
            # A phone photo takes ~60 ms to decode, and this repaints on every
            # keystroke and scroll step. Reread it only if the file changed.
            try:
                info = os.stat(image_path)
            except OSError:
                self._image = None
            else:
                key = (image_path, info.st_mtime_ns, info.st_size)
                if self._image is None or self._image[0] != key:
                    self._image = (key, QPixmap(image_path))
            if self._image is not None and not self._image[1].isNull():
                pix = self._image[1]
                painter.drawPixmap(rect, pix, QRectF(pix.rect()))
        painter.setPen(QColor(self.slide.text_color))
        title_rect = rect.adjusted(16, 16, -16, -rect.height() / 2)
        body_rect = rect.adjusted(18, rect.height() / 2, -18, -16)

        family = getattr(self.slide, "font_family", "") or self.font().family()
        bold = getattr(self.slide, "bold", True)
        italic = getattr(self.slide, "italic", False)

        from PySide6.QtGui import QFont
        title_font = QFont(family)
        title_font.setBold(bold)
        title_font.setItalic(italic)
        title_font.setPointSize(self._fit_font_size(
            self.slide.title, title_rect, self.slide.font_size + 2,
            bold=bold, italic=italic, family=family, min_size=9, max_size=22,
        ))
        painter.setFont(title_font)
        painter.drawText(
            title_rect,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom | Qt.TextFlag.TextWordWrap,
            self.slide.title,
        )

        body_font = QFont(family)
        body_font.setBold(False)
        body_font.setItalic(italic)
        body_font.setPointSize(self._fit_font_size(
            self.slide.content or "", body_rect, max(8, self.slide.font_size - 4),
            bold=False, italic=italic, family=family, min_size=7, max_size=16,
        ))
        painter.setFont(body_font)
        painter.drawText(
            body_rect,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            self.slide.content,
        )

    def _fit_font_size(
        self,
        text: str,
        rect: QRectF,
        desired: int,
        *,
        bold: bool,
        min_size: int,
        max_size: int,
        italic: bool = False,
        family: str | None = None,
    ) -> int:
        """Shrink the font until `text` (with word wrap) fits inside `rect`."""
        if not text or rect.width() <= 0 or rect.height() <= 0:
            return max(min_size, min(desired, max_size))
        from PySide6.QtGui import QFont, QFontMetricsF
        size = max(min_size, min(desired, max_size))
        while size > min_size:
            font = QFont(family or self.font().family())
            font.setBold(bold)
            font.setItalic(italic)
            font.setPointSize(size)
            metrics = QFontMetricsF(font)
            bounding = metrics.boundingRect(
                rect, int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter), text,
            )
            if bounding.width() <= rect.width() and bounding.height() <= rect.height():
                return size
            size -= 1
        return min_size


class SlideEditorPanel(QWidget):
    project_changed = Signal()

    BG_PRESETS = ["#0a0a1a", "#1a0a2e", "#0a1a0a", "#1a1a0a", "#1a0a0a", "#0d1b2a"]
    TEXT_PRESETS = ["#ffffff", "#e2e8f0", ACCENT_CYAN, ACCENT_AMBER, ACCENT_EMERALD, ACCENT_RED]

    PLACEMENTS = [
        ("Insert: push video later", "insert"),
        ("Cover video", "cover"),
        ("Overlay (transparent)", "overlay"),
    ]

    def __init__(self, project: ProjectState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self._refreshing = False
        self._loaded_duration = 0.0
        # Typing and spinbox edits mutate the slide live; one undo step per gesture.
        self.gesture = EditGesture(self)

        self.list_widget = QListWidget()
        self.list_widget.setMinimumHeight(112)
        self.list_widget.setWordWrap(True)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.currentItemChanged.connect(self._selection_changed)
        self.preview = SlidePreview()
        self.title_input = QLineEdit()
        self.content_input = CommitTextEdit()
        self.content_input.setFixedHeight(76)
        self.duration_input = QDoubleSpinBox()
        self.duration_input.setRange(0.5, 120.0)
        self.duration_input.setSingleStep(0.5)
        self.duration_input.setSuffix(" s")
        self.font_size_input = QSpinBox()
        self.font_size_input.setRange(10, 96)
        for spin in (self.duration_input, self.font_size_input):
            spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            spin.setKeyboardTracking(False)

        self.font_family_combo = QFontComboBox()
        self.font_family_combo.setEditable(False)
        self.bold_check = QCheckBox("Bold")
        self.bold_check.setChecked(True)
        self.italic_check = QCheckBox("Italic")
        self.placement_combo = QComboBox()
        for label, value in self.PLACEMENTS:
            self.placement_combo.addItem(label, value)
        self.placement_combo.setToolTip(
            "Insert: the slide gets its own time and the video after it plays later; "
            "nothing is hidden.\n"
            "Cover video: the slide replaces the footage under it, which is not shown.\n"
            "Overlay: the slide's text is drawn over the playing video."
        )

        self.title_input.textChanged.connect(self._apply_fields_live)
        self.title_input.editingFinished.connect(self.gesture.commit)
        self.content_input.textChanged.connect(self._apply_fields_live)
        self.content_input.editingFinished.connect(self.gesture.commit)
        for spin in (self.duration_input, self.font_size_input):
            spin.valueChanged.connect(self._apply_fields_live)
            spin.editingFinished.connect(self.gesture.commit)
        self.font_family_combo.currentFontChanged.connect(self._apply_fields)
        self.bold_check.toggled.connect(self._apply_fields)
        self.italic_check.toggled.connect(self._apply_fields)
        self.placement_combo.currentIndexChanged.connect(self._apply_fields)

        new_btn = QPushButton("New Slide")
        new_btn.setProperty("variant", "primary")
        add_btn = QPushButton("Place at Current Time")
        add_btn.setProperty("variant", "cyan")
        delete_btn = QPushButton("Delete Slide")
        delete_btn.setProperty("variant", "danger")
        new_btn.clicked.connect(self._create_slide)
        add_btn.clicked.connect(self._place_selected_at_current_time)
        delete_btn.clicked.connect(self._delete_selected)

        header = QHBoxLayout()
        title = QLabel("Slides")
        title.setProperty("role", "title")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(new_btn)

        style_row = QHBoxLayout()
        style_row.addWidget(self.font_family_combo, 1)
        style_row.addWidget(self.bold_check)
        style_row.addWidget(self.italic_check)

        form = QFormLayout()
        # Stack labels above fields so the form (and thus this panel) doesn't
        # demand the label+field combined width — keeps the side panel compact.
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        form.addRow("Title", self.title_input)
        form.addRow("Body", self.content_input)
        form.addRow("Duration", self.duration_input)
        form.addRow("Font", self.font_size_input)
        form.addRow("Style", style_row)
        form.addRow("Placement", self.placement_combo)

        bg_row = QHBoxLayout()
        for color in self.BG_PRESETS:
            bg_row.addWidget(self._color_button(color, lambda c=color: self._set_slide_color("background", c)))
        bg_pick = QPushButton("Custom")
        bg_pick.clicked.connect(lambda: self._choose_color("background"))
        bg_row.addWidget(bg_pick)

        text_row = QHBoxLayout()
        for color in self.TEXT_PRESETS:
            text_row.addWidget(self._color_button(color, lambda c=color: self._set_slide_color("text_color", c)))
        text_pick = QPushButton("Custom")
        text_pick.clicked.connect(lambda: self._choose_color("text_color"))
        text_row.addWidget(text_pick)

        actions = QHBoxLayout()
        actions.addWidget(add_btn)
        actions.addWidget(delete_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addLayout(header)
        layout.addWidget(self.list_widget, 1)
        layout.addWidget(self.preview)
        layout.addLayout(form)
        layout.addWidget(_section_label("Background"))
        layout.addLayout(bg_row)
        layout.addWidget(_section_label("Text Color"))
        layout.addLayout(text_row)
        layout.addLayout(actions)
        self.refresh()

    def set_project(self, project: ProjectState) -> None:
        # A pending edit was committed by the main window before the project
        # was replaced; anything left belongs to the old project.
        if project is not self.project:
            self.gesture.reset()
        self.project = project
        self.refresh()

    def select_slide(self, slide_id: str) -> None:
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item and str(item.data(Qt.ItemDataRole.UserRole)) == slide_id:
                self.list_widget.setCurrentItem(item)
                break

    def refresh(self) -> None:
        self._refreshing = True
        current_id = self._selected_id()
        self.list_widget.clear()
        for slide in self.project.slides:
            item = QListWidgetItem(self._list_text(slide))
            item.setSizeHint(QSize(0, 54))
            item.setData(Qt.ItemDataRole.UserRole, slide.id)
            self.list_widget.addItem(item)
            if slide.id == current_id:
                self.list_widget.setCurrentItem(item)
        if self.list_widget.currentItem() is None and self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)
        self._refreshing = False
        self._load_selected()

    def _color_button(self, color: str, callback) -> QPushButton:
        btn = QPushButton()
        btn.setFixedSize(24, 24)
        btn.setStyleSheet(
            f"QPushButton {{ background: {color}; border: 1px solid {BORDER_BRIGHT};"
            f" border-radius: 12px; padding: 0; }}"
            f"QPushButton:hover {{ border-color: white; }}"
        )
        btn.clicked.connect(callback)
        return btn

    def _selected_id(self) -> str | None:
        item = self.list_widget.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _selected_slide(self) -> Slide | None:
        slide_id = self._selected_id()
        if slide_id is None:
            return None
        return next((slide for slide in self.project.slides if slide.id == slide_id), None)

    def _selection_changed(self) -> None:
        if not self._refreshing:
            self.gesture.commit()
            self._load_selected()

    def _load_selected(self) -> None:
        slide = self._selected_slide()
        self._refreshing = True
        self.preview.set_slide(slide)
        for w in (
            self.title_input, self.content_input, self.duration_input,
            self.font_size_input, self.font_family_combo, self.bold_check,
            self.italic_check, self.placement_combo,
        ):
            w.setEnabled(slide is not None)
        if slide is None:
            self.title_input.clear()
            self.content_input.clear()
            self.duration_input.setValue(5.0)
            self.font_size_input.setValue(20)
            self.bold_check.setChecked(True)
            self.italic_check.setChecked(False)
            self.placement_combo.setCurrentIndex(0)
        else:
            self.title_input.setText(slide.title)
            self.content_input.setPlainText(slide.content)
            self.duration_input.setValue(slide.duration)
            self.font_size_input.setValue(slide.font_size)
            self._loaded_duration = float(self.duration_input.value())
            if slide.font_family:
                from PySide6.QtGui import QFont
                self.font_family_combo.setCurrentFont(QFont(slide.font_family))
            self.bold_check.setChecked(slide.bold)
            self.italic_check.setChecked(slide.italic)
            self.placement_combo.setCurrentIndex(
                self.placement_combo.findData(self._placement(slide))
            )
        self._refreshing = False

    def _create_slide(self) -> None:
        self.gesture.commit()
        slide = Slide(
            id=new_id(),
            title="New Slide",
            content="",
            duration=5.0,
            start_time=self.project.current_time,
            background="#0d1b2a",
            text_color="#ffffff",
            font_size=20,
        )
        # New slides take their own time so no footage disappears behind them;
        # near a clip edge they go to the edge rather than splitting the clip.
        self.project.slides.append(slide)
        self.project.insert_slide(slide, self.project.slide_insert_point(self.project.current_time))
        self.project.duration = project_end_time(self.project)
        self.project_changed.emit()
        self.refresh()
        for row in range(self.list_widget.count()):
            if self.list_widget.item(row).data(Qt.ItemDataRole.UserRole) == slide.id:
                self.list_widget.setCurrentRow(row)
                break

    def _apply_fields_live(self) -> None:
        if self._refreshing:
            return
        if self._selected_slide() is not None:
            self.gesture.begin(self.sender())
        if self._write_fields():
            self.gesture.tick()

    def _apply_fields(self) -> None:
        """Discrete controls (font family, bold, italic, overlay): one step each."""
        if self._refreshing:
            return
        self.gesture.commit()
        if self._write_fields():
            self.project_changed.emit()

    def _write_fields(self) -> bool:
        slide = self._selected_slide()
        if slide is None:
            return False
        slide.title = self.title_input.text()
        slide.content = self.content_input.toPlainText()
        duration = float(self.duration_input.value())
        if abs(duration - self._loaded_duration) > 1e-9:
            # Only a real change of the spinner: a stored duration it cannot
            # show exactly (0.3 s, 5.123 s) must not change on another edit.
            # An inserted slide pushes or pulls the video after it.
            self.project.resize_inserted_slide(slide, duration)
            self._loaded_duration = duration
        slide.font_size = int(self.font_size_input.value())
        slide.font_family = self.font_family_combo.currentFont().family()
        slide.bold = self.bold_check.isChecked()
        slide.italic = self.italic_check.isChecked()
        self._set_placement(slide, self.placement_combo.currentData())
        self.project.duration = project_end_time(self.project)
        self.preview.set_slide(slide)
        self._refresh_list_labels()
        return True

    @staticmethod
    def _placement(slide: Slide) -> str:
        if slide.overlay:
            return "overlay"
        return "insert" if slide_is_inserted(slide) else "cover"

    def _set_placement(self, slide: Slide, placement: str | None) -> None:
        if placement is None or placement == self._placement(slide):
            return
        if slide_is_inserted(slide):
            self.project.remove_slide_gap(slide)
        if placement == "insert":
            point = self.project.slide_insert_point(slide.start_time, exclude_id=slide.id)
            self.project.insert_slide(slide, point)
        else:
            slide.insert = False
            slide.overlay = placement == "overlay"

    @staticmethod
    def _list_text(slide: Slide) -> str:
        end_time = slide.start_time + slide.duration
        placement = {"insert": "inserted", "cover": "covers video", "overlay": "overlay"}[
            SlideEditorPanel._placement(slide)
        ]
        return (
            f"{slide.title or '(untitled)'}\n"
            f"{fmt_time(slide.start_time)} - {fmt_time(end_time)}  |  {slide.duration:g}s  |  {placement}"
        )

    def _refresh_list_labels(self) -> None:
        current = self._selected_id()
        for row, slide in enumerate(self.project.slides):
            item = self.list_widget.item(row)
            if item is not None:
                item.setText(self._list_text(slide))
                item.setSizeHint(QSize(0, 54))
                item.setData(Qt.ItemDataRole.UserRole, slide.id)
                if slide.id == current:
                    self.list_widget.setCurrentItem(item)

    def _set_slide_color(self, field: Literal["background", "text_color"], color: str) -> None:
        slide = self._selected_slide()
        if slide is None:
            return
        self.gesture.commit()
        setattr(slide, field, color)
        self.preview.set_slide(slide)
        self.project_changed.emit()

    def _choose_color(self, field: Literal["background", "text_color"]) -> None:
        slide = self._selected_slide()
        if slide is None:
            return
        color = QColorDialog.getColor(QColor(getattr(slide, field)), self, "Slide Color")
        if color.isValid():
            self._set_slide_color(field, color.name())

    def _place_selected_at_current_time(self) -> None:
        slide = self._selected_slide()
        if slide is None:
            return
        self.gesture.commit()
        if slide_is_inserted(slide):
            self.project.place_inserted_slide(slide, self.project.current_time)
        else:
            slide.start_time = self.project.current_time
        self.project.duration = project_end_time(self.project)
        self.project_changed.emit()
        self.refresh()

    def _delete_selected(self) -> None:
        slide_id = self._selected_id()
        if slide_id is None:
            return
        self.gesture.commit()
        selected = self._selected_slide()
        if selected is not None:
            self.project.remove_slide_gap(selected)
        self.project.slides = [slide for slide in self.project.slides if slide.id != slide_id]
        self.project.duration = project_end_time(self.project)
        self.project_changed.emit()
        self.refresh()


VIDEO_TYPE_TIPS = {
    "educational": {
        "structure": [
            "Open with patient positioning and draping overview (30-60 s).",
            "Show pre-op imaging as an intro slide before footage.",
            "Walk through anatomy identification before the procedure begins.",
            "End with post-op outcome and key teaching points.",
        ],
        "anatomy": [
            "Highlight cortical anatomy and sulcal landmarks with SAM masks.",
            "Label dural sinuses before they are opened.",
            "Mark eloquent cortex boundaries clearly with color-coded overlays.",
            "Annotate cranial nerves with arrows and consistent colors.",
        ],
        "cuts": [
            "Cut away immediately after repetitive drilling segments.",
            "Use slow-motion for complex microsurgical steps.",
            "Add a freeze-frame and label when a key structure is first exposed.",
            "Cut to close-up angles when placing clips or sutures.",
        ],
        "timing": [
            "Target 10-20 minutes for a full educational case.",
            "Each major step should be 1-3 minutes.",
            "Spend at least 2 minutes on pathology identification.",
            "Leave closure visible enough for trainees to understand it.",
        ],
        "narration": [
            "Narrate decision-making, not just actions.",
            "Call out anatomical structures as they appear.",
            "Mention tactile cues and tissue quality.",
            "Highlight what to avoid and why.",
        ],
    },
    "case-study": {
        "structure": [
            "Start with chief complaint and imaging.",
            "Describe intraoperative findings as they appear.",
            "Document complications and how they were managed.",
            "Close with post-op course and outcome.",
        ],
        "anatomy": [
            "Use SAM to delineate tumor margins from normal parenchyma.",
            "Mark vascular anatomy relevant to resection.",
            "Annotate unexpected findings with timestamped labels.",
            "Show before and after resection views.",
        ],
        "cuts": [
            "Preserve footage of unexpected findings.",
            "Time-lapse long retraction periods rather than cutting entirely.",
            "Keep decision-making moments intact.",
            "Cut between intraoperative and post-op imaging cleanly.",
        ],
        "timing": [
            "Case study videos work best at 5-12 minutes.",
            "Pre-op context: 1-2 minutes maximum.",
            "Intraoperative footage: 3-8 minutes.",
            "Post-op outcome: 1-2 minutes.",
        ],
        "narration": [
            "Discuss pre-op differential and surgical plan.",
            "Narrate key intraoperative decisions and rationale.",
            "Address complications honestly and constructively.",
            "Discuss what you would do differently.",
        ],
    },
    "surgical-report": {
        "structure": [
            "Follow chronological procedural order strictly.",
            "Document patient position, setup, and approach.",
            "Include all major operative steps with timestamps.",
            "Log blood loss, operative time, and closure method.",
        ],
        "anatomy": [
            "Document every anatomical structure encountered systematically.",
            "Label structures at first identification.",
            "Record anatomical variants.",
            "Show complete extent of resection or repair.",
        ],
        "cuts": [
            "Minimize cuts and preserve procedural completeness.",
            "Use chapter markers instead of cutting long segments.",
            "Speed up repetitive but necessary steps.",
            "Never cut during complication management.",
        ],
        "timing": [
            "Length mirrors operative time; no strict limit.",
            "Use chapter markers every 5-10 minutes.",
            "Speed up non-critical segments to reduce total length.",
            "Full closure documentation is mandatory.",
        ],
        "narration": [
            "Use precise anatomical and surgical terminology.",
            "State instrument names and implant specifications.",
            "Narrate blood loss estimates and irrigation volumes.",
            "Document deviations from the planned approach.",
        ],
    },
    "conference": {
        "structure": [
            "Hook the audience in the first 15 seconds.",
            "Show pre-op imaging briefly.",
            "Focus on the most technically impressive segments.",
            "End with one high-impact outcome image or metric.",
        ],
        "anatomy": [
            "Use bold labels legible from a distance.",
            "Annotate only 2-3 key structures.",
            "Use SAM masks to focus attention, not document everything.",
            "Remove clutter; less annotation is more.",
        ],
        "cuts": [
            "Target 3-7 minutes total.",
            "Every cut should tighten the narrative.",
            "Begin clips mid-action, not during setup.",
            "Use jump cuts freely for conference pacing.",
        ],
        "timing": [
            "Ideal conference video: 3-5 minutes.",
            "Each highlighted moment: 20-60 seconds.",
            "Pause briefly at the key surgical moment.",
            "Leave time for take-home points.",
        ],
        "narration": [
            "Lead with why this matters.",
            "State the novel technique clearly.",
            "Avoid long case history.",
            "Close with a memorable surgical pearl.",
        ],
    },
    "training": {
        "structure": [
            "Open with learning objectives.",
            "Start with relevant anatomy review.",
            "Present steps in strict sequential order.",
            "End with summary or quiz points.",
        ],
        "anatomy": [
            "Label every relevant anatomical structure.",
            "Use color coding: arteries red, veins blue, nerves yellow.",
            "Add persistent SAM masks for critical structures.",
            "Include reference anatomy when useful.",
        ],
        "cuts": [
            "Do not cut away from difficult maneuvers.",
            "Use freeze-frame and zoom for fine steps.",
            "Play critical moments twice: normal speed, then slow.",
            "Add chapter markers at every operative step.",
        ],
        "timing": [
            "Training videos can be 20-45 minutes.",
            "Spend 3-5 minutes per major operative step.",
            "Include deliberate pauses with quiz prompts.",
            "End with a 2-3 minute summary.",
        ],
        "narration": [
            "Explain the why behind every decision.",
            "Describe instrument feel and tissue feedback.",
            "Mention common errors and how to recognize them.",
            "Reference landmarks continuously.",
        ],
    },
    "research": {
        "structure": [
            "Open with hypothesis or research question.",
            "Show representative cases sequentially.",
            "Highlight the specific finding under study.",
            "Close with quantitative summary.",
        ],
        "anatomy": [
            "Apply a consistent annotation scheme across cases.",
            "Use SAM for reproducible structure segmentation.",
            "Export labeled stills as manuscript figures.",
            "Standardize color codes across the series.",
        ],
        "cuts": [
            "Keep clips equivalent in length for comparability.",
            "Show pre- and post-intervention footage for each case.",
            "Avoid stylistic cuts; prioritize consistency.",
            "Include failed cases and complications when relevant.",
        ],
        "timing": [
            "Research supplements: 3-8 minutes per case.",
            "Journal video abstracts: 2-3 minutes.",
            "Show at least 3 representative cases.",
            "Balance time equally across cases.",
        ],
        "narration": [
            "Use precise, reproducible terminology.",
            "Describe observations factually.",
            "Reference classification or grading systems.",
            "State inclusion and exclusion criteria.",
        ],
    },
}


VIDEO_GOALS = [
    ("talk-adjunct", "Talk adjunct clip"),
    ("standalone-publication", "Standalone publication"),
    ("teaching-module", "Teaching module"),
    ("m-and-m-qi", "M&M / QI review"),
    ("trainee-feedback", "Trainee feedback"),
    ("social-short", "Short-form / social"),
]


def recommended_continuous_clip_seconds(project: ProjectState) -> tuple[float, str]:
    goal = project.video_goal
    if goal == "talk-adjunct":
        minutes = project.target_presentation_minutes
        if minutes < 5:
            return 20.0, "2-4 minute talk: keep continuous operative clips under 15-20 seconds."
        if minutes <= 10:
            return 60.0, "5-10 minute talk: keep continuous operative clips under 30-60 seconds."
        if minutes <= 15:
            return 90.0, "11-15 minute talk: keep continuous operative clips under 60-90 seconds."
        return 120.0, "15+ minute talk: keep continuous operative clips under 120 seconds."
    if goal == "standalone-publication":
        return 600.0, "Publication video: target one 8-10 minute final video with 3-4 objectives."
    if goal == "teaching-module":
        return 300.0, "Teaching module: break major operative steps into 3-5 minute chapters."
    if goal == "m-and-m-qi":
        return 120.0, "M&M/QI: keep each event or decision-point segment under 2 minutes."
    if goal == "trainee-feedback":
        return 180.0, "Trainee feedback: keep focused review segments under 3 minutes."
    if goal == "social-short":
        return 45.0, "Short-form video: keep continuous clips under 45 seconds."
    return 60.0, "Keep continuous clips short and tied to one learning objective."


def project_preflight_warnings(project: ProjectState) -> list[str]:
    warnings: list[str] = []
    has_visual_media = bool(project.clips or project.slides)
    has_active_audio = project_has_active_audio_tracks(project)
    has_reviewable_media = bool(has_visual_media or has_active_audio)
    content_duration = project_end_time(project)
    max_clip_s, guidance = recommended_continuous_clip_seconds(project)
    long_clips = [
        clip for clip in project.clips
        if clip.media_type == "video" and clip.display_duration > max_clip_s
    ]
    if long_clips:
        names = ", ".join(clip.name for clip in long_clips[:3])
        extra = "" if len(long_clips) <= 3 else f" and {len(long_clips) - 3} more"
        warnings.append(f"{guidance} Over-limit clips: {names}{extra}.")
    if content_duration > 120 and not project.markers:
        warnings.append("Add chapter markers for videos longer than 2 minutes.")
    if not project.storyboard_objective.strip():
        warnings.append("Add a primary learning objective before export.")
    if not project.storyboard_steps.strip():
        warnings.append("Outline the operative steps in the storyboard.")
    if not project.intended_audience.strip():
        warnings.append("Specify the intended audience.")
    if has_reviewable_media and not project.consent_confirmed:
        warnings.append("Confirm patient consent or institutional authorization.")
    if has_reviewable_media and not project.deidentified_confirmed:
        warnings.append("Confirm de-identification before distribution.")
    if has_reviewable_media and not project.phi_review_confirmed:
        warnings.append("Complete a PHI review before export.")
    if has_active_audio and not project.audio_reviewed_for_phi:
        warnings.append(
            "Audio has not been reviewed for spoken PHI (Audio panel checkbox)."
        )
    if (
        has_visual_media
        and not project.phi_review_confirmed
        and not any(ann.type == "redact" for ann in project.annotations)
    ):
        warnings.append(
            "No redaction boxes added. Use the Redact tool (the █ button) to cover any "
            "burned-in patient identifiers — name, MRN, DOB, dates — before export."
        )
    if not project.edit_disclosure.strip():
        warnings.append("Add an edit disclosure describing cuts, speed changes, labels, or overlays.")
    tiny_labels = [ann.label for ann in project.annotations if ann.show_label and ann.font_size < 14]
    if tiny_labels:
        warnings.append("Some annotation labels may be too small for conference screens.")
    if project.video_goal in {"talk-adjunct", "standalone-publication", "teaching-module"}:
        if not has_active_audio:
            warnings.append("Consider adding narration or captions for educational clarity.")
    return warnings


class TipsPanel(QWidget):
    project_changed = Signal()

    def __init__(self, project: ProjectState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.setObjectName("infoPanel")
        self._refreshing = False

        title = QLabel("Case plan")
        title.setProperty("role", "title")
        intro = QLabel("Plan the teaching points and check what still needs review.")
        intro.setProperty("role", "muted")
        intro.setWordWrap(True)

        self.video_type = QComboBox()
        self.video_type.setAccessibleName("Video type")
        for key in VIDEO_TYPE_TIPS:
            self.video_type.addItem(key.replace("-", " ").title(), key)

        self.goal_combo = QComboBox()
        for key, label in VIDEO_GOALS:
            self.goal_combo.addItem(label, key)
        self.goal_combo.currentIndexChanged.connect(self._apply_fields)

        self.presentation_minutes = QDoubleSpinBox()
        self.presentation_minutes.setRange(1.0, 120.0)
        self.presentation_minutes.setSingleStep(1.0)
        self.presentation_minutes.setSuffix(" min")
        self.presentation_minutes.valueChanged.connect(self._apply_fields)

        self.audience_input = QLineEdit()
        self.audience_input.setPlaceholderText("Residents, fellows, conference audience...")
        self.audience_input.editingFinished.connect(self._apply_fields)

        self.story_fields: dict[str, QTextEdit] = {}
        story_specs = [
            ("storyboard_objective", "Objective", "What should the viewer learn?"),
            ("storyboard_case_context", "Case Context", "Brief presentation, imaging, setup."),
            ("storyboard_key_anatomy", "Key Anatomy", "Structures that must be labeled."),
            ("storyboard_steps", "Operative Steps", "Stepwise story beats or chapters."),
            ("storyboard_decision_points", "Decision Points", "Why cuts, maneuvers, or strategy changed."),
            ("storyboard_teaching_pearl", "Pearl / Pitfall", "What to avoid or remember."),
            ("storyboard_final_point", "Final Point", "Closing takeaway."),
        ]

        storyboard_layout = QFormLayout()
        for attr, label, placeholder in story_specs:
            field = QTextEdit()
            field.setAcceptRichText(False)
            field.setPlaceholderText(placeholder)
            field.setFixedHeight(58 if attr != "storyboard_steps" else 82)
            field.textChanged.connect(self._apply_fields)
            self.story_fields[attr] = field
            storyboard_layout.addRow(label, field)

        self.consent_check = QCheckBox("Patient consent / institutional authorization confirmed")
        self.staff_check = QCheckBox("Staff notice/consent addressed when applicable")
        self.deid_check = QCheckBox("Video is de-identified")
        self.phi_check = QCheckBox("PHI review completed")
        for checkbox in (
            self.consent_check, self.staff_check, self.deid_check, self.phi_check,
        ):
            checkbox.stateChanged.connect(self._apply_fields)

        self.edit_disclosure = QTextEdit()
        self.edit_disclosure.setAcceptRichText(False)
        self.edit_disclosure.setPlaceholderText("Example: repetitive drilling shortened; labels and overlays added.")
        self.edit_disclosure.setFixedHeight(66)
        self.edit_disclosure.textChanged.connect(self._apply_fields)

        self.guidance = QTextEdit()
        self.guidance.setReadOnly(True)
        self.guidance.setFixedHeight(230)

        form = QFormLayout()
        form.addRow("Video type", self.video_type)
        form.addRow("Video goal", self.goal_combo)
        form.addRow("Talk Length", self.presentation_minutes)
        form.addRow("Audience", self.audience_input)

        privacy_layout = QVBoxLayout()
        privacy_layout.setSpacing(4)
        privacy_layout.addWidget(self.consent_check)
        privacy_layout.addWidget(self.staff_check)
        privacy_layout.addWidget(self.deid_check)
        privacy_layout.addWidget(self.phi_check)
        privacy_layout.addWidget(QLabel("Edit Disclosure"))
        privacy_layout.addWidget(self.edit_disclosure)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(_section_label("Storyboard"))
        layout.addLayout(storyboard_layout)
        layout.addWidget(_section_label("Privacy / Distribution"))
        layout.addLayout(privacy_layout)
        layout.addWidget(_section_label("Guidance / Preflight"))
        layout.addWidget(self.guidance)
        self.refresh()

    def set_project(self, project: ProjectState) -> None:
        self.project = project
        self.refresh()

    def refresh(self) -> None:
        self._refreshing = True
        self.video_type.setCurrentIndex(self.video_type.findData(self.project.video_type))
        idx = self.goal_combo.findData(self.project.video_goal)
        self.goal_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.presentation_minutes.setValue(float(self.project.target_presentation_minutes))
        self.audience_input.setText(self.project.intended_audience)
        for attr, field in self.story_fields.items():
            field.setPlainText(str(getattr(self.project, attr)))
        self.consent_check.setChecked(self.project.consent_confirmed)
        self.staff_check.setChecked(self.project.staff_notice_confirmed)
        self.sync_review_checks()
        self.edit_disclosure.setPlainText(self.project.edit_disclosure)
        self._refreshing = False
        self._refresh_guidance()

    def sync_review_checks(self) -> None:
        with QSignalBlocker(self.deid_check), QSignalBlocker(self.phi_check):
            self.deid_check.setChecked(self.project.deidentified_confirmed)
            self.phi_check.setChecked(self.project.phi_review_confirmed)

    def _apply_fields(self) -> None:
        if self._refreshing:
            return
        self.project.video_goal = str(self.goal_combo.currentData())
        self.project.target_presentation_minutes = float(self.presentation_minutes.value())
        self.project.intended_audience = self.audience_input.text()
        for attr, field in self.story_fields.items():
            setattr(self.project, attr, field.toPlainText())
        self.project.consent_confirmed = self.consent_check.isChecked()
        self.project.staff_notice_confirmed = self.staff_check.isChecked()
        # Editing case notes must never re-confirm a stale privacy check.
        if self.sender() is self.deid_check:
            self.project.deidentified_confirmed = self.deid_check.isChecked()
        if self.sender() is self.phi_check:
            self.project.phi_review_confirmed = self.phi_check.isChecked()
        self.project.edit_disclosure = self.edit_disclosure.toPlainText()
        self._refresh_guidance()
        self.project_changed.emit()

    def _refresh_guidance(self) -> None:
        tips = VIDEO_TYPE_TIPS.get(self.project.video_type, VIDEO_TYPE_TIPS["educational"])
        title = self.project.video_type.replace("-", " ").title()
        _limit, clip_guidance = recommended_continuous_clip_seconds(self.project)
        warnings = project_preflight_warnings(self.project)
        sections = [
            ("Structure", ACCENT_AMBER, tips["structure"]),
            ("Anatomy to Label", ACCENT_CYAN, tips["anatomy"]),
            ("Cut Strategy", ACCENT_SLIDES, tips["cuts"]),
            ("Timing", ACCENT_EMERALD, tips["timing"]),
            ("Narration", ACCENT_RED, tips["narration"]),
        ]
        html = [
            f"<h3 style='color:{TEXT_PRIMARY}; margin-bottom:0;'>Guidance</h3>",
            f"<p style='color:{TEXT_MUTED};'>For: {title} video</p>",
            f"<p style='color:{ACCENT_CYAN};'><b>Duration rule:</b> {clip_guidance}</p>",
        ]
        if warnings:
            html.append(f"<h3 style='color:{ACCENT_RED}; margin-top:12px;'>Preflight Issues</h3><ul>")
            for warning in warnings:
                html.append(f"<li style='color:{TEXT_SECONDARY}; margin-bottom:6px;'>{warning}</li>")
            html.append("</ul>")
        else:
            html.append(f"<p style='color:{ACCENT_EMERALD};'><b>Preflight:</b> No blocking issues found.</p>")
        for heading, color, items in sections:
            html.append(f"<h3 style='color:{color}; margin-top:14px;'>{heading}</h3>")
            html.append("<ul>")
            for item in items:
                html.append(f"<li style='color:{TEXT_SECONDARY}; margin-bottom:6px;'>{item}</li>")
            html.append("</ul>")
        self.guidance.setHtml("".join(html))
