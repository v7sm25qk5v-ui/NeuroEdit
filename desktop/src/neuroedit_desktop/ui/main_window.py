from __future__ import annotations

import copy
import json
import math
import os
import shutil
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, SimpleQueue

from PySide6.QtCore import QEvent, QEventLoop, QMimeData, QPoint, QPropertyAnimation, QThread, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QImage,
    QKeySequence,
    QPalette,
    QShortcut,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QDialog,
    QInputDialog,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QStyle,
    QStyleOptionFrame,
    QStylePainter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from PySide6.QtCore import QSettings

from neuroedit_desktop import __version__, diagnostics
from neuroedit_desktop.export_plan import source_fps
from neuroedit_desktop.models import (
    CLIP_SPEEDS,
    SCHEMA_VERSION,
    Annotation,
    PanelType,
    ProjectState,
    SamPoint,
    Slide,
    VideoClip,
    new_id,
)
from neuroedit_desktop import project_copy
from neuroedit_desktop.project_store import (
    ProjectStore,
    manifest_schema_version,
    rebase_managed_assets,
)
from neuroedit_desktop.sam_backend import SamBackend
from neuroedit_desktop.ui import styles as ui_styles
from neuroedit_desktop.ui.branding import (
    _identity_mark_path,
    _render_svg_pixmap,
    _wordmark_font,
)
from neuroedit_desktop.ui.dialogs import (
    ExportDialog,
    ExportHistoryDialog,
    PhiReviewDialog,
    SamSetupDialog,
    StorageLocationDialog,
    default_project_root,
    legacy_project_root,
    migrate_storage_root,
    recommended_preset_key,
    recommended_project_root,
)
from neuroedit_desktop.ui.project_library import ProjectLibraryDialog
from neuroedit_desktop.ui.canvas import AnnotationGraphicsItem, VideoGraphicsView
from neuroedit_desktop.ui.sam_workers import (
    SamDownloadWorker,
    SamProbeWorker,
    SamPropagationWorker,
    SamSegmentWorker,
)
from neuroedit_desktop.ui.sam_panel import SamPanel
from neuroedit_desktop.ui.sam_workflow import SamWorkflowMixin
from neuroedit_desktop.ui.export_workflow import ExportWorkflowMixin
from neuroedit_desktop.ui.audio_preview import AudioPreview
from neuroedit_desktop.ui.history import HistoryMixin
from neuroedit_desktop.ui.media_import_worker import MediaImportWorker
from neuroedit_desktop.ui.scrub_preview import ScrubDecoder, ScrubFrame, ScrubTarget
from neuroedit_desktop.ui.labels_panel import (
    ANATOMY_PRESETS,
    SWATCH_COLORS,
    LabelsPanel,
    _load_custom_presets,
)
from neuroedit_desktop.ui.main_window_utils import (
    IMAGE_EXTENSIONS,
    MASK_PALETTE,
    VIDEO_EXTENSIONS,
    delete_orphan_masks,
    format_time,
    hex_to_rgb,
    propagation_window_s,
    referenced_clip_paths,
    referenced_mask_paths,
)
from neuroedit_desktop.ui.editor_panels import (
    AudioPanel,
    MediaExplorerPanel,
    RichTimelineWidget,
    SlideEditorPanel,
    TipsPanel,
    project_end_time,
)
from neuroedit_desktop.ui.export_worker import ExportWorker
from neuroedit_desktop.ui.styles import (
    ACCENT_CYAN, BG_CARD, BORDER_BRIGHT,
    TEXT_MUTED, TEXT_PRIMARY, TEXT_SECONDARY, VIDEO_CANVAS,
)
from neuroedit_desktop.media_convert import (
    MEDIA_DIR_NAME,
    convert_to_working_copy,
    is_stale_conversion_file,
    is_working_copy_name,
    needs_conversion,
)
from neuroedit_desktop.stills import read_upright_image as _read_upright_image
from neuroedit_desktop.ui.tutorial import (
    TutorialOverlay,
    build_default_steps,
    project_has_user_content,
)
from neuroedit_desktop.video_probe import VideoProbe, probe_video

__all__ = [
    "AnnotationGraphicsItem",
    "SamDownloadWorker",
    "SamProbeWorker",
    "SamPropagationWorker",
    "SamSegmentWorker",
    "VideoGraphicsView",
    "ExportDialog",
    "ExportHistoryDialog",
    "ExportWorker",
    "IMAGE_EXTENSIONS",
    "LabelsPanel",
    "MASK_PALETTE",
    "PhiReviewDialog",
    "SamSetupDialog",
    "StorageLocationDialog",
    "VIDEO_EXTENSIONS",
    "delete_orphan_masks",
    "default_project_root",
    "format_time",
    "hex_to_rgb",
    "legacy_project_root",
    "migrate_storage_root",
    "propagation_window_s",
    "recommended_preset_key",
    "recommended_project_root",
    "referenced_mask_paths",
]

TOOL_SYMBOLS = {
    "select": "cursorarrow", "arrow": "arrow.up.right", "text": "textformat",
    "rect": "rectangle", "ellipse": "circle", "brush": "paintbrush.pointed",
    "sam": "scope", "redact": "eye.slash",
}

TOOLS = [
    ("select", "Select", "V"),
    ("arrow", "Arrow", "A"),
    ("text", "Text", "T"),
    ("rect", "Box", "R"),
    ("ellipse", "Ellipse", "E"),
    ("brush", "Brush", "B"),
    ("sam", "SAM points", "S"),
    ("redact", "Redact", "X"),
]

PANELS: dict[PanelType, str] = {
    "edit": "Edit", "labels": "Labels", "slides": "Slides",
    "audio": "Audio", "sam": "SAM", "tips": "Case plan",
}

# Seconds a clip file's stat result is trusted during playback ticks.
_MEDIA_STAT_TTL = 1.0


@dataclass
class _PlaybackCue:
    """The next clip the cue player is decoding ahead of a cut."""

    clip_id: str
    path: str
    target_ms: int
    seek_issued: bool = False
    ready: bool = False


class _CaseNameEdit(QLineEdit):
    """Shows the beginning of a long name at rest; typing still adds to its end."""

    # A context menu or another app only borrows the focus: keep the selection.
    _BORROWED = (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason)

    def paintEvent(self, event) -> None:  # noqa: N802
        # Elide only the painted title. Keep the full value for editing and copying.
        if not self.hasFocus() and not self.hasSelectedText() and self.text():
            option = QStyleOptionFrame()
            self.initStyleOption(option)
            rect = self.style().subElementRect(QStyle.SubElement.SE_LineEditContents, option, self)
            rect.adjust(2, 0, -2, 0)
            text = option.fontMetrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
            if text != self.text():
                painter = QStylePainter(self)
                painter.drawPrimitive(QStyle.PrimitiveElement.PE_PanelLineEdit, option)
                painter.setPen(option.palette.color(QPalette.ColorRole.Text))
                painter.drawText(rect, self.alignment(), text)
                painter.end()
                return
        super().paintEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802
        if event.reason() not in self._BORROWED:
            self.end(False)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        if event.reason() not in self._BORROWED:
            self.home(False)


class MainWindow(HistoryMixin, ExportWorkflowMixin, SamWorkflowMixin, QMainWindow):
    def __init__(self, *, defer_media: bool = False) -> None:
        super().__init__()
        self.project = ProjectState()
        self.store = ProjectStore.create(default_project_root())
        self.sam_backend = SamBackend()
        self.dirty = False

        # Undo/redo: snapshots of document state before each mutation.
        self._undo_stack: list[bytes] = []
        self._redo_stack: list[bytes] = []
        self._undo_hashes: list[str] = []
        self._redo_hashes: list[str] = []
        self._undo_sizes: list[int] = []
        self._redo_sizes: list[int] = []
        self._autosave_snapshot: dict | None = None
        self._history_limit = 50
        self._history_bytes_limit = 64 * 1024 * 1024
        self._restoring = False  # True while applying a history snapshot
        self._media_warnings_shown: set[str] = set()
        self._media_problem_cache: dict[tuple[str, str, int, int], VideoProbe | str | None] = {}
        # (media type, path) -> (monotonic time of last stat, cache key).
        # Split clips share a source and can reuse its readability check.
        self._media_stat_cache: dict[tuple[str, str], tuple[float, tuple[str, str, int, int]]] = {}
        self._project_end_time_cache: float | None = None

        # Set when an unreadable autosave was moved aside: its masks/audio/stills
        # may still be referenced by that file, so orphan cleanup must not run.
        self._preserved_unreadable: Path | None = None
        self._autosave_blocked_path: Path | None = None
        if self.store.project_path.exists():
            try:
                self.store, self.project = ProjectStore.open(self.store.project_path)
            except Exception as exc:
                self._preserve_unreadable_autosave(exc)

        self.setWindowTitle(f"NeuroEdit — {self.project.project_name}")
        self.setObjectName("mainWindow")
        self.setAcceptDrops(True)
        # Minimum window size is computed from the real pane widths once the
        # central UI is built (see the end of _build_central_ui).
        self._build_media()
        self._build_actions()
        self._build_menubar()
        self._build_header()
        self._build_central_ui()
        QApplication.instance().installEventFilter(self)
        self._build_statusbar()
        self._apply_project_access()
        self._warn_if_newer_project(self.project)
        self._build_autosave()
        self._sam_probe_started = False
        self._startup_sam_timer = QTimer(self)
        self._startup_sam_timer.setSingleShot(True)
        self._startup_sam_timer.timeout.connect(self._load_sam_backend)
        self._startup_media_timer = None
        self._startup_media_cancel = None
        if not defer_media:
            self._validate_loaded_project_media("Autosave restore")
            self._load_active_clip()
        self.refresh()
        # Seed history with initial project state.
        initial_snapshot = self._snapshot()
        initial_payload = self._snapshot_payload(initial_snapshot)
        self._undo_stack.append(initial_payload)
        self._undo_hashes.append(self._payload_hash(initial_payload))
        self._undo_sizes.append(len(initial_payload))
        self._update_history_actions()
        # Defer the first-run prompt until the window has actually painted.
        self._startup_tutorial_timer = QTimer(self)
        self._startup_tutorial_timer.setSingleShot(True)
        self._startup_tutorial_timer.timeout.connect(self._maybe_show_first_run_tutorial)
        self._startup_tutorial_timer.start(400)

    def _preserve_unreadable_autosave(self, exc: Exception) -> None:
        """Move the unreadable autosave aside BEFORE anything can autosave over it."""
        bad_path = self.store.project_path
        if ProjectStore.has_newer_manifest(bad_path):
            self.store.is_read_only = True
            QMessageBox.warning(
                self, "Cannot read newer project",
                "Update NeuroEdit to open this project. The original files were left in place.",
            )
            return
        try:
            preserved = ProjectStore.preserve_unreadable(bad_path)
        except Exception as move_exc:  # noqa: BLE001
            # Keep the store where it is but never autosave over the bad file.
            self._autosave_blocked_path = bad_path
            self._preserved_unreadable = bad_path
            QMessageBox.warning(
                self, "Autosave restore failed",
                f"{exc}\n\nThe unreadable autosave could not be read or moved aside "
                f"({move_exc}):\n{bad_path}\n\nAutosave is off for this session so that "
                "file is not overwritten. Use Save As to keep any new work.",
            )
            return
        self._preserved_unreadable = preserved
        QMessageBox.warning(
            self, "Autosave restore failed",
            f"{exc}\n\nThe unreadable autosave was kept, unchanged, at:\n{preserved}\n"
            "Starting a new project.",
        )

    # ── Media ──────────────────────────────────────────────────────────────

    def eventFilter(self, watched, event):  # noqa: N802
        # Commit a panel's pending keyboard/wheel edit before input elsewhere
        # can mutate the document (timeline, canvas, another panel, or shortcut).
        if event.type() in (
            QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress,
            QEvent.Type.Wheel, QEvent.Type.Shortcut,
        ):
            target = watched
            while target is not None and not isinstance(target, QWidget):
                target = target.parent()
            if target is not None and (target is self or self.isAncestorOf(target)):
                for panel in (self.audio_panel, self.slides_panel, self.labels_panel):
                    if target is not panel and not panel.isAncestorOf(target):
                        panel.gesture.commit()
        return super().eventFilter(watched, event)

    def _build_media(self) -> None:
        self._scrub_project: ProjectState | None = None
        self._scrub_decoder: ScrubDecoder | None = None
        self._scrub_target: ScrubTarget | None = None
        self._scrub_frame: ScrubFrame | None = None
        self._scrub_resume_play = False
        self._scrub_frame_timer = QTimer(self)
        self._scrub_frame_timer.setInterval(16)
        self._scrub_frame_timer.timeout.connect(self._poll_scrub_frame)
        self._scrub_still: str | None = None
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        # Cue player: while playback nears a cut, it loads the next clip and
        # decodes its first frame paused, on its own hidden surface. At the
        # cut the two players (and their surfaces and audio outputs) trade
        # places, so the cut is instant. Seeking the playing player instead
        # stalls for most of a second on long-GOP footage.
        self._cue_player = QMediaPlayer(self)
        self._cue_audio = QAudioOutput(self)
        self._cue_audio.setMuted(True)
        self._cue_player.setAudioOutput(self._cue_audio)
        self._cue: _PlaybackCue | None = None
        for player in (self.player, self._cue_player):
            player.positionChanged.connect(
                lambda ms, p=player: p is self.player and self._position_changed(ms)
            )
            player.durationChanged.connect(
                lambda ms, p=player: p is self.player and self._duration_changed(ms)
            )
            player.mediaStatusChanged.connect(
                lambda status, p=player: self._media_status_changed(status)
                if p is self.player
                else p is self._cue_player and self._cue_status_changed(status)
            )
        # A seek issued right after setSource() is silently dropped because the
        # media isn't loaded yet, so a trimmed clip would play from 0 instead of
        # its trim_start. We stash the intended seek (and whether to play) here
        # and apply it from _media_status_changed once the media reports loaded.
        self._pending_seek_ms: int | None = None
        self._pending_play = False
        self.audio.setVolume(self.project.volume)
        self._timeline_playing = False
        self.audio_preview = AudioPreview(self)
        self.audio_preview.error.connect(lambda message: self.statusBar().showMessage(message, 6000))
        self._last_timeline_tick = time.monotonic()
        self.timeline_clock = QTimer(self)
        self.timeline_clock.setInterval(33)
        self.timeline_clock.timeout.connect(self._tick_timeline_playback)

    # ── Actions ────────────────────────────────────────────────────────────

    def _build_actions(self) -> None:
        self.new_action = QAction("New Project", self)
        self.new_action.setShortcut("Ctrl+N")
        self.open_action = QAction("Open Project…", self)
        self.open_action.setShortcut("Ctrl+O")
        self.open_library_action = QAction("Project Library…", self)
        self.open_library_action.setShortcut("Ctrl+Shift+O")
        self.save_action = QAction("Save", self)
        self.save_action.setShortcut("Ctrl+S")
        self.save_as_action = QAction("Save Project As…", self)
        self.save_as_action.setShortcut("Ctrl+Shift+S")
        self.import_video_action = QAction("Add Video Files (Keep in Place)…", self)
        self.import_video_action.setShortcut("Ctrl+I")
        self.link_video_folder_action = QAction(
            "Link Video Folder (Keep Files in Place)…", self
        )
        self.import_image_action = QAction("Import Image…", self)
        self.import_image_action.setShortcut("Ctrl+Shift+I")
        self.relink_media_action = QAction("Relink Unavailable Media…", self)
        self.relink_media_action.triggered.connect(self._relink_media)

        self.tutorial_action = QAction("Tutorial", self)
        self.tutorial_action.setShortcut("F1")
        self.tutorial_action.triggered.connect(self.start_tutorial)

        self.about_action = QAction("About NeuroEdit", self)
        self.about_action.triggered.connect(self._show_about)
        self.check_updates_action = QAction("Check for Updates…", self)
        self.check_updates_action.triggered.connect(self._check_for_updates)

        # Dev-only: timestamped paint/load/export/SAM timing log for manual QA.
        self.diagnostics_action = QAction("Performance Diagnostics (Developer)", self)
        self.diagnostics_action.setCheckable(True)
        settings_enabled = QSettings("NeuroEdit", "Desktop").value(
            "diagnostics/enabled", False, type=bool
        )
        if settings_enabled and not diagnostics.is_enabled():
            diagnostics.set_enabled(True)
        self.diagnostics_action.setChecked(diagnostics.is_enabled())
        self.diagnostics_action.toggled.connect(self._toggle_diagnostics)

        self.reveal_diagnostics_action = QAction("Reveal Diagnostics Log", self)
        self.reveal_diagnostics_action.setEnabled(diagnostics.is_enabled())
        self.reveal_diagnostics_action.triggered.connect(
            lambda: self._reveal_path(diagnostics.log_path())
        )

        self.undo_action = QAction("Undo", self)
        self.undo_action.setShortcut("Ctrl+Z")
        self.undo_action.setEnabled(False)

        self.redo_action = QAction("Redo", self)
        self.redo_action.setShortcuts(["Ctrl+Shift+Z", "Ctrl+Y"])
        self.redo_action.setEnabled(False)

        self.split_clip_action = QAction("Split Clip", self)
        self.split_clip_action.setShortcut("Ctrl+B")
        self.split_clip_action.triggered.connect(
            lambda: self.timeline._cut_active_clip()
        )

        self.duplicate_annotation_action = QAction("Duplicate Annotation at Playhead", self)
        self.duplicate_annotation_action.setShortcut("Ctrl+D")
        self.duplicate_annotation_action.triggered.connect(self._duplicate_selected_annotation)

        self.delete_annotation_action = QAction("Delete Annotation", self)
        self.delete_annotation_action.triggered.connect(self._delete_selected_annotation)

        self.phi_review_action = QAction("Guided PHI Review…", self)
        self.phi_review_action.triggered.connect(lambda *_: self._start_phi_review())

        self.export_movie_action = QAction("Export Movie…", self)
        self.export_movie_action.setShortcut(QKeySequence("Ctrl+E"))  # ⌘E on macOS
        self.export_movie_action.triggered.connect(lambda *_: self._export_project())

        self.export_captions_action = QAction("Export Captions (SRT/VTT)…", self)
        self.export_captions_action.triggered.connect(self._export_captions)

        self.export_history_action = QAction("Export History…", self)
        self.export_history_action.triggered.connect(self._show_export_history)

        self.storage_location_action = QAction("Project Storage Location…", self)
        self.storage_location_action.triggered.connect(self._change_storage_location)

        self.theme_action_group = QActionGroup(self)
        self.theme_action_group.setExclusive(True)
        self.theme_actions: dict[ui_styles.ThemeMode, QAction] = {}
        for mode, label in [
            ("light", "Light"),
            ("dark", "Dark"),
            ("system", "System"),
        ]:
            action = QAction(label, self)
            action.setCheckable(True)
            action.setData(mode)
            action.triggered.connect(
                lambda checked=False, m=mode: self._set_theme_mode(m, checked)
            )
            self.theme_action_group.addAction(action)
            self.theme_actions[mode] = action
        self.theme_actions[ui_styles.stored_theme_mode()].setChecked(True)

        self.new_action.triggered.connect(self._new_project)
        self.open_action.triggered.connect(self._open_project)
        self.open_library_action.triggered.connect(self._open_project_library)
        self.save_action.triggered.connect(self._save_project)
        self.save_as_action.triggered.connect(self._save_project_as)
        self.import_video_action.triggered.connect(self._import_video)
        self.link_video_folder_action.triggered.connect(self._link_video_folder)
        self.import_image_action.triggered.connect(self._import_image)
        self.undo_action.triggered.connect(self.undo)
        self.redo_action.triggered.connect(self.redo)

    # ── Menu bar ──────────────────────────────────────────────────────────

    def _build_menubar(self) -> None:
        menubar = self.menuBar()
        file_menu = menubar.addMenu("File")
        file_menu.addAction(self.new_action)
        file_menu.addAction(self.open_action)
        file_menu.addAction(self.open_library_action)
        self.recent_menu = file_menu.addMenu("Open Recent")
        file_menu.addSeparator()
        file_menu.addAction(self.save_action)
        file_menu.addAction(self.save_as_action)
        file_menu.addSeparator()
        file_menu.addAction(self.import_video_action)
        file_menu.addAction(self.link_video_folder_action)
        file_menu.addAction(self.import_image_action)
        file_menu.addAction(self.relink_media_action)
        file_menu.addSeparator()
        file_menu.addAction(self.export_movie_action)
        file_menu.addAction(self.export_captions_action)
        file_menu.addAction(self.export_history_action)
        file_menu.addSeparator()
        file_menu.addAction(self.storage_location_action)
        self._rebuild_recent_menu()

        edit_menu = menubar.addMenu("Edit")
        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.split_clip_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.duplicate_annotation_action)
        edit_menu.addAction(self.delete_annotation_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.phi_review_action)

        view_menu = menubar.addMenu("View")
        appearance_menu = view_menu.addMenu("Appearance")
        for mode in ("light", "dark", "system"):
            appearance_menu.addAction(self.theme_actions[mode])

        help_menu = menubar.addMenu("Help")
        help_menu.addAction(self.tutorial_action)
        help_menu.addAction(self.check_updates_action)
        help_menu.addSeparator()
        help_menu.addAction(self.diagnostics_action)
        help_menu.addAction(self.reveal_diagnostics_action)
        help_menu.addSeparator()
        help_menu.addAction(self.about_action)

    def _check_for_updates(self) -> None:
        from neuroedit_desktop.ui.update_workflow import UpdateWorkflow

        if getattr(self, "_update_workflow", None) is None:
            self._update_workflow = UpdateWorkflow(self)
        self._update_workflow.show()

    def _set_theme_mode(self, mode: ui_styles.ThemeMode, checked: bool = True) -> None:
        if not checked:
            return
        ui_styles.save_theme_mode(mode)
        self._apply_theme_mode(mode)
        self.statusBar().showMessage(f"Appearance set to {mode.title()}", 3000)

    def _apply_theme_mode(self, mode: ui_styles.ThemeMode) -> None:
        app = QApplication.instance()
        if app is not None:
            # A restyle sends tens of thousands of events, none of them input.
            app.removeEventFilter(self)
            # Each list would otherwise measure all its rows several times.
            lists = self.findChildren(QListWidget)
            for widget in lists:
                widget.setUniformItemSizes(True)
            try:
                ui_styles.apply_app_style(app, mode)
            finally:
                app.installEventFilter(self)
                for widget in lists:
                    widget.setUniformItemSizes(False)
                    widget.scheduleDelayedItemsLayout()
        self._sync_imported_theme_tokens()
        self._restyle_theme_widgets()
        self.refresh()

    def _sync_imported_theme_tokens(self) -> None:
        from neuroedit_desktop.ui import editor_panels

        for name in ui_styles.EXPORTED_COLOR_NAMES:
            value = getattr(ui_styles, name)
            if name in globals():
                globals()[name] = value
            if hasattr(editor_panels, name):
                setattr(editor_panels, name, value)
        editor_panels.TimelineCanvas.TRACKS = [
            ("video", "Video", ui_styles.TIMELINE_VIDEO),
            ("audio", "Audio", ui_styles.TIMELINE_AUDIO),
            ("slides", "Slides", ui_styles.TIMELINE_SLIDES),
            ("annotations", "Labels", ui_styles.ACCENT_EMERALD),
            ("markers", "Markers", ui_styles.TIMELINE_MARKERS),
        ]

    def _restyle_theme_widgets(self) -> None:
        if hasattr(self, "labels_panel"):
            self.labels_panel.restyle_presets()
        if hasattr(self, "width_label"):
            self.width_label.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px;")
        if hasattr(self, "video_view"):
            self.video_view.setStyleSheet(f"background: {VIDEO_CANVAS};")
        if hasattr(self, "timeline"):
            self.timeline.trash.restyle()
            self.timeline.canvas._static_cache = None
            self.timeline.canvas._static_cache_key = None
            self.timeline.canvas.update()
        self._restyle_identity()

    def _restyle_identity(self) -> None:
        """Re-render the header mark and wordmark for the active theme. Called on
        build and whenever appearance/themeMode changes (light ↔ dark)."""
        logo = getattr(self, "_header_logo", None)
        if logo is not None:
            theme = ui_styles.resolve_theme_mode()
            pixmap = _render_svg_pixmap(_identity_mark_path(theme), 32)
            if pixmap is not None:
                logo.setPixmap(pixmap)
            else:  # SVG unavailable (e.g. QtSvg plugin missing): fall back to glyph
                logo.setText("⬡")
                logo.setStyleSheet(
                    f"QLabel {{ color: {TEXT_PRIMARY}; font-size: 18px; font-weight: 900; }}"
                )
        wordmark = getattr(self, "_header_wordmark", None)
        if wordmark is not None:
            wordmark.setStyleSheet(f"color: {TEXT_PRIMARY}; background: transparent;")

    # ── Header bar ─────────────────────────────────────────────────────

    def _build_header(self) -> None:
        header = QWidget()
        header.setObjectName("appHeader")
        header.setFixedHeight(92)

        # Two rows so the toolbar never overflows / overlaps at higher display
        # scaling: row 1 = identity, history, project, panels, export;
        # row 2 = the annotation drawing tools.
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(4)
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(4)
        outer = QVBoxLayout(header)
        outer.setContentsMargins(14, 8, 14, 8)
        outer.setSpacing(6)
        outer.addLayout(row1)
        outer.addLayout(row2)
        layout = row1

        # Identity lockup: theme-matched aperture+scalpel mark + live wordmark.
        logo = QLabel()
        logo.setFixedSize(32, 32)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._header_logo = logo
        layout.addWidget(logo)

        name_label = QLabel("NeuroEdit")
        name_label.setFont(_wordmark_font(15))
        self._header_wordmark = name_label
        layout.addWidget(name_label)
        self._restyle_identity()

        layout.addWidget(self._vdivider())

        # Undo / redo
        for action, glyph, symbol in [
            (self.undo_action, "↶", "arrow.uturn.backward"),
            (self.redo_action, "↷", "arrow.uturn.forward"),
        ]:
            btn = QPushButton(glyph)
            btn.setAccessibleName(action.text())
            btn.setToolTip(f"{action.text()} ({action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)})")
            btn.setFixedSize(32, 32)
            btn.setProperty("role", "iconButton")
            ui_styles.set_symbol(btn, symbol, icon_only=True)
            btn.clicked.connect(action.trigger)
            action.changed.connect(lambda b=btn, a=action: b.setEnabled(a.isEnabled()))
            btn.setEnabled(action.isEnabled())
            layout.addWidget(btn)

        layout.addWidget(self._vdivider())

        # Project name
        self.project_name = _CaseNameEdit(self.project.project_name)
        self.project_name.setObjectName("caseName")
        self.project_name.setMinimumWidth(136)
        self.project_name.setMaximumWidth(480)
        self.project_name.setAccessibleName("Case name")
        self.project_name.setPlaceholderText("Project name")
        self.project_name.editingFinished.connect(self._project_name_changed)
        layout.addWidget(self.project_name, 10)

        # Right side of row 1: panel tabs + export
        row1.addStretch(1)

        self.panel_buttons: dict[str, QPushButton] = {}
        self.panel_group = QButtonGroup(self)
        self.panel_group.setExclusive(True)
        switch = QWidget()
        switch.setObjectName("panelSwitch")
        tabs = QHBoxLayout(switch)
        tabs.setContentsMargins(2, 2, 2, 2)
        tabs.setSpacing(1)
        row1.addWidget(switch)
        row1.addSpacing(6)
        for panel, label in PANELS.items():
            btn = QPushButton(label)
            btn.setProperty("role", "panelTab")
            btn.setCheckable(True)
            btn.setFixedHeight(28)
            btn.clicked.connect(lambda _=False, p=panel: self._set_panel(p))
            self.panel_group.addButton(btn)
            self.panel_buttons[panel] = btn
            tabs.addWidget(btn)
            if panel == self.project.active_panel:
                btn.setChecked(True)

        self.review_btn = QPushButton("Review PHI")
        self.review_btn.setToolTip("Check footage, narration and captions for patient identifiers")
        self.review_btn.clicked.connect(self.phi_review_action.trigger)
        row1.addWidget(self.review_btn)
        self.export_btn = QPushButton("Export")
        self.export_btn.setObjectName("exportButton")
        self.export_btn.setProperty("variant", "primary")
        self.export_btn.setFixedHeight(32)
        self.export_btn.clicked.connect(self._export_button_clicked)
        row1.addWidget(self.export_btn)

        # ── Row 2: annotation drawing tools ──────────────────────────────
        layout = row2

        # Tool buttons
        self.tool_buttons: dict[str, QPushButton] = {}
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        for tool, label, key in TOOLS:
            btn = QPushButton(label)
            btn.setToolTip(f"{label} ({key})")
            btn.setFixedHeight(30)
            btn.setCheckable(True)
            btn.setProperty("role", "panelTab")
            btn.clicked.connect(lambda _=False, t=tool: self._set_tool(t))
            self.tool_group.addButton(btn)
            self.tool_buttons[tool] = btn
            layout.addWidget(btn)
            if tool == self.project.active_tool:
                btn.setChecked(True)

        self._tool_divider = self._vdivider()
        layout.addWidget(self._tool_divider)
        self.tool_hint = QLabel()
        self.tool_hint.setProperty("role", "muted")
        layout.addWidget(self.tool_hint)
        self.draw_options = QWidget()
        layout = QHBoxLayout(self.draw_options)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        row2.addWidget(self.draw_options)
        # Color swatches
        self.swatch_group = QButtonGroup(self)
        self.swatch_group.setExclusive(True)
        self._swatch_buttons: dict[str, QPushButton] = {}
        for color in SWATCH_COLORS:
            btn = QPushButton()
            btn.setFixedSize(18, 18)
            btn.setToolTip(color)
            btn.setAccessibleName(f"Annotation color {color}")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, c=color: self._set_color_from_swatch(c))
            self.swatch_group.addButton(btn)
            self._swatch_buttons[color] = btn
            layout.addWidget(btn)

        # Custom color picker
        self.color_picker_btn = QPushButton()
        self.color_picker_btn.setFixedSize(18, 18)
        self.color_picker_btn.setToolTip("Custom color…")
        self.color_picker_btn.setAccessibleName("Choose a custom annotation color")
        self.color_picker_btn.clicked.connect(self._choose_color)
        layout.addWidget(self.color_picker_btn)

        layout.addWidget(self._vdivider())

        # Stroke width slider
        self.width_slider = QSlider(Qt.Orientation.Horizontal)
        self.width_slider.setAccessibleName("Stroke width")
        self.width_slider.setRange(1, 20)
        self.width_slider.setValue(self.project.draw_width)
        self.width_slider.setFixedWidth(68)
        self.width_slider.valueChanged.connect(self._width_changed)
        layout.addWidget(self.width_slider)

        self.width_label = QLabel(f"{self.project.draw_width}px")
        self.width_label.setFixedWidth(28)
        self.width_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.width_label.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px;")
        layout.addWidget(self.width_label)

        layout.addWidget(self._vdivider())

        # Label selector
        self.label_input = QComboBox()
        self.label_input.setAccessibleName("Annotation label")
        self.label_input.setEditable(True)
        self.label_input.setFixedWidth(154)
        self.label_input.addItem("")
        for label, _color in ANATOMY_PRESETS:
            self.label_input.addItem(label)
        for label in _load_custom_presets():
            self.label_input.addItem(label)
        self.label_input.setEditText(self.project.draw_label)
        if self.label_input.lineEdit() is not None:
            self.label_input.lineEdit().setPlaceholderText("Label…")
        self.label_input.currentTextChanged.connect(self._label_changed)
        layout.addWidget(self.label_input)

        row2.addStretch(1)

        # Install as top widget (no native toolbar). Wrap the two-row header in a
        # horizontal scroll area so a narrow window scrolls the toolbar instead
        # of clipping its right-hand controls (panel tabs / Export).
        container = QWidget()
        container.setObjectName("appRoot")
        vbox = QVBoxLayout(container)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)
        header_scroll = QScrollArea()
        header_scroll.setObjectName("headerScroll")
        header_scroll.setWidget(header)
        header_scroll.setWidgetResizable(True)
        header_scroll.setFrameShape(QFrame.Shape.NoFrame)
        header_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll_bar = header_scroll.horizontalScrollBar()
        header_scroll.setFixedHeight(header.height())
        scroll_bar.rangeChanged.connect(
            lambda low, high: header_scroll.setFixedHeight(
                header.height() + (scroll_bar.sizeHint().height() if high > low else 0)
            )
        )
        vbox.addWidget(header_scroll)
        self._header_widget = header
        self._main_container = container
        self._main_vbox = vbox
        self.setCentralWidget(container)

    # Below this width the tool names alone fit beside the drawing options.
    TOOL_SYMBOLS_MIN_WIDTH = 1180

    def _refresh_tool_symbols(self) -> None:
        roomy = self.width() >= self.TOOL_SYMBOLS_MIN_WIDTH
        for tool, button in self.tool_buttons.items():
            if roomy and button.icon().isNull():
                ui_styles.set_symbol(button, TOOL_SYMBOLS[tool])
            elif not roomy and not button.icon().isNull():
                button.setIcon(QIcon())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._refresh_tool_symbols()
        self.timeline.set_compact_toolbar(self.width() < self.TOOL_SYMBOLS_MIN_WIDTH)

    def _vdivider(self) -> QWidget:
        d = QFrame()
        d.setFrameShape(QFrame.Shape.VLine)
        d.setFixedSize(1, 18)
        d.setProperty("role", "headerDivider")
        return d

    def _swatch_css(self, color: str, checked: bool = False) -> str:
        border = f"2px solid {TEXT_PRIMARY}" if checked else f"1px solid {BORDER_BRIGHT}"
        return (
            f"QPushButton {{ border-radius: 9px; padding: 0; border: {border}; background: {color}; }}"
            f"QPushButton:hover, QPushButton:focus {{ border: 2px solid {ui_styles.SELECTION_OUTLINE}; }}"
        )

    # ── Central UI (video + panels + timeline) ────────────────────────────

    def _build_central_ui(self) -> None:
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        main_splitter = QSplitter(Qt.Orientation.Vertical)
        main_splitter.setChildrenCollapsible(False)
        body_layout.addWidget(main_splitter, 1)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Video column
        video_column = QWidget()
        video_column.setObjectName("videoColumn")
        # Keep the video preview usable; stops the splitter or a narrow window
        # from squeezing the video pane to nothing.
        video_column.setMinimumWidth(360)
        video_column_layout = QVBoxLayout(video_column)
        video_column_layout.setContentsMargins(0, 0, 0, 0)
        video_column_layout.setSpacing(0)

        self.video_view = VideoGraphicsView(self.project)
        self.video_view.setStyleSheet(f"background: {VIDEO_CANVAS};")
        self.player.setVideoOutput(self.video_view.video_item)
        self._cue_player.setVideoOutput(self.video_view.cue_video_item)
        self.video_view.cue_frame_changed.connect(self._cue_frame_arrived)
        self.video_view.sam_point_added.connect(self._add_sam_point)
        self.video_view.annotation_added.connect(self._add_annotation)
        self.video_view.selection_changed.connect(self._on_view_selection_changed)
        self.video_view.annotation_mutated.connect(self._on_annotation_mutated)
        self.video_view.edit_committed.connect(self._commit_canvas_edit)
        self.video_view.delete_selected_requested.connect(self._delete_selected_annotation)
        self.video_view.edit_label_requested.connect(self._start_inline_label_edit)
        video_column_layout.addWidget(self.video_view, 1)

        # Playback controls bar
        controls_frame = QFrame()
        controls_frame.setObjectName("controlsBar")
        controls = QHBoxLayout(controls_frame)
        controls.setContentsMargins(12, 8, 12, 8)
        controls.setSpacing(8)

        skip_back_btn = QPushButton("⏮")
        skip_back_btn.setFixedSize(32, 32)
        skip_back_btn.setToolTip("Skip to start")
        skip_back_btn.clicked.connect(lambda: self._seek_global(0))

        back_btn = QPushButton("⟨")
        back_btn.setFixedSize(32, 32)
        back_btn.setToolTip("Previous frame (Left Arrow)")
        back_btn.clicked.connect(lambda: self._step_frame(-1))

        self.play_button = QPushButton("▶")
        self.play_button.setObjectName("playButton")
        self.play_button.setFixedSize(38, 38)
        self.play_button.setProperty("variant", "primary")
        self.play_button.setToolTip("Play or pause (Space)")
        self.play_button.clicked.connect(self._toggle_play)

        fwd_btn = QPushButton("⟩")
        fwd_btn.setFixedSize(32, 32)
        fwd_btn.setToolTip("Next frame (Right Arrow)")
        fwd_btn.clicked.connect(lambda: self._step_frame(1))

        for b in (skip_back_btn, back_btn, self.play_button, fwd_btn):
            b.setProperty("role", "iconButton")
            b.setAccessibleName(b.toolTip())

        ui_styles.set_symbol(skip_back_btn, "backward.end.fill", icon_only=True)
        ui_styles.set_symbol(back_btn, "chevron.left", icon_only=True)
        ui_styles.set_symbol(fwd_btn, "chevron.right", icon_only=True)

        controls.addWidget(skip_back_btn)
        controls.addWidget(back_btn)
        controls.addWidget(self.play_button)
        controls.addWidget(fwd_btn)

        # The timeline owns the live readout, including trim previews.
        self.timeline = RichTimelineWidget(self.project)
        controls.addWidget(self.timeline.time_label)

        self.take_still_btn = QPushButton("Take Still")
        self.take_still_btn.setProperty("role", "quietAction")
        ui_styles.set_symbol(self.take_still_btn, "camera")
        self.take_still_btn.setToolTip("Capture the current preview and insert it as a slide.")
        self.take_still_btn.clicked.connect(self._take_still)
        controls.addWidget(self.take_still_btn)

        # Speed button
        self.speed_btn = QPushButton("1×")
        self.speed_btn.setFixedSize(60, 28)
        self.speed_btn.setToolTip(
            "Preview speed only. In the viewer or timeline use , to slow down, . to speed up and / for 1×."
        )
        self.speed_btn.setProperty("role", "rateButton")
        speeds = QMenu(self.speed_btn)
        speeds.addSection("Preview speed")
        for speed in CLIP_SPEEDS:
            action = speeds.addAction(f"{speed:g}×")
            action.setCheckable(True)
            action.setData(speed)
        speeds.triggered.connect(lambda action: self._set_preview_speed(action.data()))
        self.speed_btn.setMenu(speeds)

        # Timeline
        # Share one full-width transport/editing bar above the tracks. Keep the
        # timeline controls scrollable when the window is narrow.
        self.timeline.layout().removeWidget(self.timeline.toolbar_scroll)
        controls.addWidget(self.timeline.toolbar_scroll, 1)
        controls.addWidget(self.speed_btn)
        self.timeline.layout().insertWidget(0, controls_frame)
        self.timeline.refresh()
        self.timeline.seek_requested.connect(self._seek_global)
        self.timeline.scrub_requested.connect(self._preview_scrub)
        self.timeline.scrub_finished.connect(self._finish_scrub)
        self.timeline.scrub_cancelled.connect(self._settle_cancelled_scrub)
        self.video_view.scrub_seek_failed.connect(self._on_scrub_seek_failed)
        self.timeline.project_changed.connect(self._mark_review_relevant_project_dirty)
        self.timeline.canvas.edit_preview_changed.connect(self._invalidate_project_end_time)
        self.timeline.view_changed.connect(self._mark_timeline_view_dirty)
        self.timeline.item_activated.connect(self._timeline_item_activated)
        self.timeline.setMinimumHeight(160)
        self._install_editor_shortcuts()

        self.media_panel = MediaExplorerPanel(self.project)
        self.media_panel.import_videos_requested.connect(self._import_video)
        self.media_panel.link_video_folder_requested.connect(self._link_video_folder)
        self.media_panel.import_images_requested.connect(self._import_image)
        self.media_panel.file_import_requested.connect(self._import_media_file)
        self.media_panel.clip_selected.connect(self._select_media_clip)
        self.media_scroll = QScrollArea()
        self.media_scroll.setObjectName("mediaExplorerScroll")
        self.media_scroll.setWidget(self.media_panel)
        self.media_scroll.setWidgetResizable(True)
        self.media_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.media_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.media_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.media_scroll.setMinimumWidth(250)
        self.media_scroll.setMinimumHeight(0)
        self._media_stack = QStackedWidget()
        self._media_stack.addWidget(self.media_scroll)
        splitter.addWidget(self._media_stack)
        splitter.addWidget(video_column)

        # Right panel
        self.panels = QStackedWidget()
        self.panels.setObjectName("rightPanel")
        self.panels.setMinimumHeight(0)
        self.sam_panel = SamPanel(self.project)
        self.labels_panel = LabelsPanel(self.project)
        self.tips_panel = TipsPanel(self.project)
        self.tips_panel.video_type.activated.connect(self._video_type_changed)
        self.slides_panel = SlideEditorPanel(self.project)
        self.audio_panel = AudioPanel(
            self.project,
            self.store.project_path.parent / "audio",
        )

        self.sam_panel.segment_requested.connect(self._run_segmentation)
        self.sam_panel.propagate_requested.connect(self._run_propagation)
        self.sam_panel.clear_points_requested.connect(self._clear_sam_points)
        self.sam_panel.undo_point_requested.connect(self._undo_sam_point)
        self.sam_panel.points_enabled_changed.connect(self._set_sam_points_enabled)
        self.sam_panel.mode_changed.connect(self._set_sam_mode)
        self.sam_panel.delete_weights_requested.connect(self._delete_sam_weights)
        self.sam_panel.mask_visibility_changed.connect(self._set_annotation_visibility)
        self.sam_panel.mask_renamed.connect(self._update_annotation_label)
        self.sam_panel.mask_deleted.connect(self._delete_annotation)
        self.sam_panel.mask_selected.connect(self._on_panel_selection_changed)
        self.sam_panel.mask_retrack_requested.connect(self._retrack_mask)
        self.sam_panel.install_deps_requested.connect(self._show_sam_install_help)
        self.sam_panel.download_weights_requested.connect(self._show_sam_setup)
        self.sam_panel.cancel_requested.connect(self._cancel_sam_jobs)
        self.labels_panel.delete_requested.connect(self._delete_annotation)
        self.labels_panel.duplicate_requested.connect(self._duplicate_annotation)
        self.labels_panel.set_start_to_playhead.connect(self._set_annotation_start_to_playhead)
        self.labels_panel.set_end_to_playhead.connect(self._set_annotation_end_to_playhead)
        self.labels_panel.seek_requested.connect(self._seek_global)
        self.labels_panel.preset_selected.connect(self._apply_label_preset)
        self.labels_panel.duration_changed.connect(self._update_annotation_duration)
        self.labels_panel.label_text_changed.connect(self._update_annotation_label)
        self.labels_panel.color_changed.connect(self._update_annotation_color)
        self.labels_panel.font_size_changed.connect(self._update_annotation_font_size)
        self.labels_panel.stroke_width_changed.connect(self._update_annotation_stroke)
        self.labels_panel.opacity_changed.connect(self._update_annotation_opacity)
        self.labels_panel.show_label_changed.connect(self._update_annotation_show_label)
        self.labels_panel.selection_changed.connect(self._on_panel_selection_changed)
        self.tips_panel.project_changed.connect(self._mark_project_metadata_dirty)
        self.slides_panel.project_changed.connect(self._mark_review_relevant_project_dirty)
        self.audio_panel.project_changed.connect(self._mark_review_relevant_project_dirty)
        # Sliders and text fields mutate live; each gesture is one undo step.
        for panel in (self.audio_panel, self.slides_panel):
            panel.gesture.begun.connect(self._invalidate_review_attestations)
            panel.gesture.changed.connect(self._mark_review_relevant_live_dirty)
            panel.gesture.committed.connect(self._commit_gesture_edit)
        self.labels_panel.gesture.begun.connect(self._invalidate_review_attestations)
        self.labels_panel.gesture.committed.connect(self._commit_gesture_edit)
        self.audio_panel.review_state_changed.connect(self._mark_project_metadata_dirty)
        self.audio_panel.seek_requested.connect(self._seek_global)
        self.audio_panel.export_captions_requested.connect(self._export_captions)

        self.inspector_panels = {
            "labels": self.labels_panel, "slides": self.slides_panel,
            "audio": self.audio_panel, "sam": self.sam_panel, "tips": self.tips_panel,
        }
        for panel_widget in self.inspector_panels.values():
            self.panels.addWidget(panel_widget)

        self.panel_scroll = QScrollArea()
        self.panel_scroll.setObjectName("rightPanelScroll")
        self.panel_scroll.setWidget(self.panels)
        self.panel_scroll.setFrameShape(QFrame.Shape.NoFrame)
        # Fade only the visible inspector area. The video and timeline never
        # take part in the effect or wait for it to complete.
        opacity = QGraphicsOpacityEffect()
        opacity.setEnabled(False)
        self.panel_scroll.viewport().setGraphicsEffect(opacity)
        self._panel_fade = QPropertyAnimation(opacity, b"opacity", self)
        self._panel_fade.setStartValue(0.75)
        self._panel_fade.setEndValue(1.0)
        self._panel_fade.finished.connect(lambda: opacity.setEnabled(False))
        self.panel_scroll.setWidgetResizable(True)
        self.panel_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.panel_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # Never let the right pane be narrower than its widest panel's content,
        # so panels don't clip / horizontally scroll when the window is resized.
        # The vertical scrollbar (always present — panels are taller than the
        # viewport) eats into the viewport width on non-overlay styles, so it
        # must be part of the minimum or every panel scrolls sideways by
        # exactly its width.
        chrome_width = (
            self.panel_scroll.verticalScrollBar().sizeHint().width()
            + 2 * self.panel_scroll.frameWidth()
        )
        panel_min = self.panels.minimumSizeHint().width() + chrome_width
        self.panel_scroll.setMinimumWidth(panel_min)
        self.panel_scroll.setMinimumHeight(0)
        splitter.addWidget(self.panel_scroll)
        # Stretch factors: media list and side panel hold their size; the
        # video column absorbs window-resize deltas. The user can drag the
        # splitter handles to repartition any of the three.
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setCollapsible(2, False)
        splitter.setSizes([260, 900, panel_min])
        splitter.setMinimumHeight(0)

        main_splitter.addWidget(splitter)
        main_splitter.addWidget(self.timeline)
        main_splitter.setStretchFactor(0, 1)
        main_splitter.setStretchFactor(1, 0)
        main_splitter.setSizes([500, self.timeline.maximumHeight()])

        self._main_vbox.addWidget(body, 1)

        # Window floor that fits media + video + the side panel at their content
        # widths, so narrowing the window can never clip the panels. The header
        # scrolls above this width, so it is never the binding constraint.
        self.setMinimumSize(
            self.media_scroll.minimumWidth() + video_column.minimumWidth() + panel_min + 30,
            600,
        )

    def _install_editor_shortcuts(self) -> None:
        """Install transport keys only on the two editing canvases, so Space
        and arrow keys remain available inside text and numeric fields."""
        self.editor_shortcuts: dict[str, list[QShortcut]] = {}
        bindings = (
            ("play_pause", "Space", lambda: self._toggle_play()),
            ("previous_frame", "Left", lambda: self._step_frame(-1)),
            ("next_frame", "Right", lambda: self._step_frame(1)),
            ("slower", ",", lambda: self._step_preview_speed(-1)),
            ("faster", ".", lambda: self._step_preview_speed(1)),
            ("normal_speed", "/", lambda: self._set_preview_speed(1.0)),
        )
        for target in (self.video_view, self.timeline.canvas):
            for name, sequence, callback in bindings:
                shortcut = QShortcut(QKeySequence(sequence), target)
                shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                shortcut.activated.connect(callback)
                self.editor_shortcuts.setdefault(name, []).append(shortcut)
        self.tool_shortcuts: dict[str, QShortcut] = {}
        for tool, _label, sequence in TOOLS:
            shortcut = QShortcut(QKeySequence(sequence), self.video_view)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda selected=tool: self._set_tool(selected))
            self.tool_shortcuts[tool] = shortcut

    # ── Status bar ────────────────────────────────────────────────────────

    def _build_statusbar(self) -> None:
        bar = QStatusBar()
        self.setStatusBar(bar)
        bar.messageChanged.connect(
            lambda message: bar.setToolTip(str(self.store.project_path) if message == "Autosaved" else "")
        )
        bar.showMessage("Ready")

    # ── Refresh ───────────────────────────────────────────────────────────

    def refresh(self) -> None:
        review = getattr(self, "_phi_review_panel", None)
        if review is not None and review.project is not self.project:
            review.reject()
        if (getattr(self.video_view, "showing_scrub_frame", False)
                and self.video_view.annotation_item.project is not self.project):
            self._seek_global(self.project.current_time)
        self.project_name.blockSignals(True)
        self.project_name.setText(self.project.project_name)
        if not self.project_name.hasFocus():
            self.project_name.home(False)
        self.project_name.setToolTip(self.project.project_name)
        self.project_name.blockSignals(False)

        self.label_input.blockSignals(True)
        self.label_input.setEditText(self.project.draw_label)
        self.label_input.blockSignals(False)

        self.width_slider.blockSignals(True)
        self.width_slider.setValue(self.project.draw_width)
        self.width_slider.blockSignals(False)
        self.width_label.setText(f"{self.project.draw_width}px")

        tool = self.project.active_tool
        for key, btn in self.tool_buttons.items():
            btn.setChecked(key == tool)
        hints = {
            "select": "Select a label to move or resize it." if self.project.annotations else "",
            "sam": "Click the image to place segmentation points.",
            "redact": "Drag over identifiers. The box covers the entire video by default.",
        }
        self.tool_hint.setText(hints.get(tool, ""))
        self.tool_hint.setVisible(bool(self.tool_hint.text()))
        self.draw_options.setVisible(tool not in hints)
        self._tool_divider.setVisible(tool not in hints or bool(self.tool_hint.text()))
        self.width_slider.setVisible(tool != "text")
        self.width_label.setVisible(tool != "text")

        # Color swatches
        selected = self.project.draw_color.lower()
        # A custom color or anatomy preset may not have a matching swatch.
        self.swatch_group.setExclusive(False)
        for color, btn in self._swatch_buttons.items():
            btn.setChecked(color == selected)
            style = self._swatch_css(color, checked=btn.isChecked())
            if btn.styleSheet() != style:
                btn.setStyleSheet(style)
        self.swatch_group.setExclusive(True)
        custom = selected not in self._swatch_buttons
        style = self._swatch_css(QColor(selected).name() if custom else BG_CARD, checked=custom)
        if self.color_picker_btn.styleSheet() != style:
            self.color_picker_btn.setStyleSheet(style)

        active = self.project.active_panel
        self.panel_buttons.get(active, self.panel_buttons["edit"]).setChecked(True)
        panel = self.inspector_panels.get(active)
        changed = self.panel_scroll.isHidden() or self.panels.currentWidget() is not panel
        self.panel_scroll.setVisible(panel is not None)
        if panel is not None and changed:
            self.panels.setCurrentWidget(panel)
            if ui_styles.motion_enabled(self):
                self._panel_fade.stop()
                self._panel_fade.setDuration(120)
                self._panel_fade.targetObject().setEnabled(True)
                self._panel_fade.start()
        # Importing the optional SAM runtime competes with playback and can
        # delay an immediate quit. Only probe when the editor shows SAM.
        if (self.project.active_panel == "sam" and not self._sam_probe_started
                and not self._startup_sam_timer.isActive()):
            self._startup_sam_timer.start(0)

        self.audio_preview.sync(self.project, self._timeline_playing)
        self.video_view.set_project(self.project)
        self.timeline.set_project(self.project)
        self.media_panel.set_project(self.project)
        self.sam_panel.set_project(self.project)
        self.labels_panel.set_project(self.project)
        self.tips_panel.set_project(self.project)
        self.slides_panel.set_project(self.project)
        self.audio_panel.set_project(
            self.project,
            self.store.project_path.parent / "audio",
        )
        self.video_view.update_annotations()
        self._refresh_preview_speed()

    # ── Helpers ───────────────────────────────────────────────────────────

    def _invalidate_review_attestations(self) -> None:
        """Require fresh review after content that can introduce PHI changes."""
        self.project.phi_review_confirmed = False
        self.project.deidentified_confirmed = False
        self.project.audio_reviewed_for_phi = False
        self.project.phi_review_progress = {}
        if hasattr(self, "tips_panel"):
            self.tips_panel.sync_review_checks()
        review = getattr(self, "_phi_review_panel", None)
        if review is not None and review.project is self.project:
            review.invalidate_progress()
        project_path = getattr(getattr(self, "store", None), "project_path", None)
        if isinstance(project_path, Path) and not getattr(self.store, "is_read_only", False):
            try:
                (project_path.parent / ".neuroedit-thumbnail.jpg").unlink()
            except OSError:
                pass

    def _has_active_background_job(self) -> bool:
        for attr in (
            "_export_thread",
            "_sam_segment_thread",
            "_sam_propagation_thread",
        ):
            thread = getattr(self, attr, None)
            if thread is not None:
                try:
                    if thread.isRunning():
                        return True
                except RuntimeError:
                    continue
        return False

    def _confirm_project_replacement(self) -> bool:
        self._flush_pending_edits()
        self._finish_pending_autosave(wait=True)
        if self._has_active_background_job():
            QMessageBox.information(
                self,
                "Background work in progress",
                "Finish or cancel the current export or SAM job before changing projects.",
            )
            return False
        if not self.dirty or getattr(self.store, "is_read_only", False):
            return True
        reply = QMessageBox.question(
            self,
            "Unsaved Changes",
            "Save changes to the current project before switching projects?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Cancel:
            return False
        if reply == QMessageBox.StandardButton.Save:
            self._save_project()
            return not self.dirty
        return True

    def _activate_project(
        self, store: ProjectStore, project: ProjectState,
        *, history: tuple[list[bytes], list[bytes]] | None = None,
    ) -> None:
        self._flush_pending_edits()  # record it against the project it belongs to
        self._finish_pending_autosave(wait=True)
        self._cancel_restored_media_check()
        self._cancel_scrub_preview()
        overlay = getattr(self, "_tutorial_overlay", None)
        if overlay is not None:
            overlay.close()
        self._timeline_playing = False
        self.timeline_clock.stop()
        self.audio_preview.stop()
        self._pending_seek_ms = None
        self._pending_play = False
        self.play_button.setText("▶")
        player = getattr(self, "player", None)
        if player is not None:
            player.stop()
        if getattr(self, "_cue_player", None) is not None:
            self._clear_cue(release=True)
        self.store = store
        self.project = project
        self.dirty = False
        if hasattr(self, "_header_widget"):
            self._apply_project_access()
        if hasattr(self, "_media_warnings_shown"):
            self._media_warnings_shown.clear()
        if hasattr(self, "_media_problem_cache"):
            self._media_problem_cache.clear()
        if hasattr(self, "_media_stat_cache"):
            self._media_stat_cache.clear()
        self._invalidate_project_end_time()
        if history is None:
            self._seed_history()
            self._warn_if_newer_project(project)
        else:
            self._adopt_history(*history)

    def _warn_if_newer_project(self, project: ProjectState) -> None:
        if project.loaded_schema_version <= SCHEMA_VERSION:
            return
        QMessageBox.warning(
            self, "Project from a newer version",
            "This project was saved by a newer version of NeuroEdit and opened "
            "read-only. To edit it here, use File → Save a Compatible Copy. "
            "The copy may lose information this version cannot read.",
        )

    def _apply_project_access(self) -> None:
        read_only = self.store.is_read_only
        # A future autosave that could not be parsed has no compatible content to save.
        can_save = not read_only or self.project.loaded_schema_version > SCHEMA_VERSION
        self.save_action.setEnabled(can_save)
        self.save_as_action.setEnabled(can_save)
        self.setAcceptDrops(not read_only)
        for widget in (
            self._header_widget, self.media_panel, self.panels, self.timeline,
            self.timeline.toolbar_scroll, self.video_view, self.take_still_btn,
        ):
            widget.setEnabled(not read_only)
        for action in (
            self.import_video_action, self.link_video_folder_action,
            self.import_image_action, self.relink_media_action,
            self.split_clip_action, self.duplicate_annotation_action,
            self.delete_annotation_action, self.phi_review_action,
            self.tutorial_action, self.export_movie_action, self.export_captions_action,
        ):
            action.setEnabled(not read_only)
        self.save_as_action.setText("Save a Compatible Copy…" if read_only else "Save Project As…")
        self._update_title()

    def _adopt_history(self, undo: list[bytes], redo: list[bytes]) -> None:
        """Keep an existing undo session (Save As copies the document, it does
        not start a new one)."""
        self._undo_stack = list(undo)
        self._redo_stack = list(redo)
        self._undo_hashes = [self._payload_hash(p) for p in self._undo_stack]
        self._redo_hashes = [self._payload_hash(p) for p in self._redo_stack]
        self._undo_sizes = [len(p) for p in self._undo_stack]
        self._redo_sizes = [len(p) for p in self._redo_stack]
        self._autosave_snapshot = None
        self._update_history_actions()

    def _migrate_history_payloads(
        self, payloads: list[bytes], old_root: Path, new_root: Path, name: str,
        copied: dict[Path, Path],
    ) -> list[bytes]:
        """Point old undo/redo snapshots at the migrated copies of managed assets
        (and the new project name). A snapshot that cannot be migrated keeps its
        old-folder paths, which still resolve because Save As never deletes the
        original folder's assets.

        Reuse the live project's copy plan, including renamed collisions."""
        migrated = []
        for payload in payloads:
            try:
                snapshot_project = ProjectState.from_dict(json.loads(payload))
                self._migrate_managed_assets(
                    snapshot_project, old_root, new_root,
                    lambda source, _destination: copied.get(source),
                )
                snapshot_project.project_name = name
                migrated.append(self._snapshot_payload(self._snapshot(snapshot_project.to_dict())))
            except Exception:
                migrated.append(payload)
        return migrated

    def _mark_project_metadata_dirty(self) -> None:
        self._autosave_snapshot = None
        self._record_dirty()
        self._update_title()

    def _invalidate_project_end_time(self) -> None:
        self._project_end_time_cache = None
        self.project.invalidate_playback()

    def _project_end_time(self) -> float:
        cached = self._project_end_time_cache
        if cached is None:
            cached = project_end_time(self.project)
            self._project_end_time_cache = cached
        self.project.duration = cached
        return cached

    # ── Tutorial ──────────────────────────────────────────────────────────

    def _load_tutorial_video(self) -> None:
        """Load the bundled tutorial clip when no clips are present yet."""
        if self.project.clips or project_has_user_content(self):
            return  # the tutorial must not add to a project that already has work
        video_path = Path(__file__).parent.parent / "resources" / "tutorial_clip.mp4"
        if not video_path.exists():
            return
        clip = self._add_video_clip(video_path)
        if clip is not None:
            self._tutorial_clip_id = clip.id
            self.project.active_clip_id = clip.id
            self._load_active_clip()
            self._mark_dirty()

    def _show_about(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("About NeuroEdit")
        dlg.setFixedWidth(420)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(32, 32, 32, 24)
        layout.setSpacing(16)

        # Identity lockup: theme-matched mark + live wordmark, centered.
        theme = ui_styles.resolve_theme_mode()
        lockup = QHBoxLayout()
        lockup.setSpacing(11)  # ≈ 0.33 × wordmark size
        lockup.addStretch()
        mark_pix = _render_svg_pixmap(_identity_mark_path(theme), 52)
        if mark_pix is not None:
            mark = QLabel()
            mark.setFixedSize(52, 52)
            mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            mark.setPixmap(mark_pix)
            lockup.addWidget(mark)
        title = QLabel("NeuroEdit")
        title.setFont(_wordmark_font(26))
        title.setStyleSheet(f"color: {TEXT_PRIMARY}; background: transparent;")
        lockup.addWidget(title)
        lockup.addStretch()
        layout.addLayout(lockup)

        version_label = QLabel(f"v{__version__}")
        version_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        version_label.setStyleSheet(f"font-size: 12px; color: {ACCENT_CYAN};")
        layout.addWidget(version_label)

        desc = QLabel(
            "Standalone desktop video editor for preparing operative video\n"
            "for conference, research, and educational use."
        )
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc.setWordWrap(True)
        desc.setStyleSheet(f"font-size: 12px; color: {TEXT_SECONDARY}; line-height: 1.5;")
        layout.addWidget(desc)

        disclaimer = QLabel(
            "Not a medical device. Not FDA-cleared. Not for clinical decision-making."
        )
        disclaimer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        disclaimer.setWordWrap(True)
        disclaimer.setStyleSheet(
            f"font-size: 10px; color: {TEXT_MUTED}; font-style: italic;"
        )
        layout.addWidget(disclaimer)

        layout.addSpacing(8)
        btn = QPushButton("Close")
        btn.setProperty("variant", "primary")
        btn.setFixedWidth(100)
        btn.clicked.connect(dlg.accept)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        dlg.exec()

    def start_tutorial(self) -> None:
        if getattr(self.store, "is_read_only", False):
            return
        existing = getattr(self, "_tutorial_overlay", None)
        if existing is not None and not existing.isHidden():
            existing.close()
        self._load_tutorial_video()
        steps = build_default_steps(self)
        overlay = TutorialOverlay(self, steps)
        overlay.finished.connect(lambda: setattr(self, "_tutorial_overlay", None))
        self._tutorial_overlay = overlay

    def _maybe_prompt_storage_location(self) -> None:
        settings = QSettings("NeuroEdit", "Desktop")
        if settings.value("storage/projectRoot", ""):
            return
        if settings.value("storage/promptShown", False, type=bool):
            return
        self._change_storage_location()

    def _change_storage_location(self) -> None:
        old_root = default_project_root()
        dialog = StorageLocationDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        root = dialog.chosen_root()
        settings = QSettings("NeuroEdit", "Desktop")
        settings.setValue("storage/projectRoot", str(root))
        settings.setValue("storage/promptShown", True)
        if root != old_root:
            self._offer_storage_migration(old_root, root)
        # Move the autosave target only when the open project is an untouched
        # scratch project still pointed at the old default location.
        is_scratch = (
            not self.project.clips
            and not self.project.audio_tracks
            and not self.project.slides
            and not self.project.annotations
        )
        if (is_scratch and not self.dirty and self.store.project_path.parent != root
                and not self.store.is_read_only
                and not ProjectStore.has_newer_manifest(root / "project.json")):
            self.store = ProjectStore.create(root)
        self.statusBar().showMessage(f"New projects will be stored in {root}", 5000)

    def _offer_storage_migration(self, old_root: Path, new_root: Path) -> None:
        """Safe migration when the storage root changes: copy (never move) the
        previous autosave contents — project.json, masks, stills, audio may all
        hold PHI, so nothing is deleted until the user verifies the copy."""
        try:
            has_content = old_root.exists() and any(old_root.iterdir())
        except OSError:
            has_content = False
        if not has_content:
            return
        if ProjectStore.has_newer_manifest(new_root / "project.json"):
            QMessageBox.warning(
                self, "Storage location contains a newer project",
                "Choose another storage location to preserve the project already there.",
            )
            return
        reply = QMessageBox.question(
            self,
            "Copy existing autosave data?",
            f"The previous storage location contains project data:\n{old_root}\n\n"
            f"Copy it to the new location?\n{new_root}\n\n"
            "Files are copied, not moved — the originals stay in place until "
            "you verify the new location and remove them yourself.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._finish_pending_autosave(wait=True)
        error = migrate_storage_root(old_root, new_root)
        if error:
            QMessageBox.warning(
                self,
                "Migration incomplete",
                f"Some files could not be copied:\n{error}\n\n"
                "The previous location was left untouched.",
            )
            return
        # Re-point the open scratch store if it lived under the old root, so
        # future autosaves land in the migrated copy.
        if not self.store.is_read_only and self.store.project_path.parent == old_root:
            self._flush_pending_edits()
            dirty = self.dirty

            def relocated(data):
                data["managed_asset_root"] = str(old_root)
                rebase_managed_assets(data, new_root)
                del data["managed_asset_root"]
                return data

            def relocate_history(stack):
                return [self._snapshot_payload(relocated(json.loads(payload))) for payload in stack]

            self._activate_project(
                ProjectStore(new_root / self.store.project_path.name),
                ProjectState.from_dict(relocated(self.project.to_dict())),
                history=(relocate_history(self._undo_stack), relocate_history(self._redo_stack)),
            )
            self.dirty = dirty
            self._load_active_clip()
            self.refresh()
            self._update_title()
        self.statusBar().showMessage(
            "Autosave data copied to the new location (originals kept).", 6000
        )

    def _start_phi_review(self, on_finished: Callable[[], None] | None = None) -> None:
        panel = getattr(self, "_phi_review_panel", None)
        if panel is not None:
            panel.jump_btn.setFocus()
            return
        self._flush_pending_edits()
        panel = PhiReviewDialog(self.project, self)
        panel.setWindowFlags(Qt.WindowType.Widget)
        self._phi_review_panel = panel
        self.review_btn.setEnabled(False)

        def seek_section(time_s: float) -> None:
            if self._timeline_playing:
                self._toggle_play()
            self._seek_global(time_s)
            self.timeline.scroll.ensureVisible(
                round(time_s * self.project.zoom) + self.timeline.canvas.LABEL_W, 0,
            )

        def save_progress() -> None:
            if self.project is panel.project:
                self.project.phi_review_progress = panel.progress_dict()
                self._mark_project_metadata_dirty()

        def finish(result: int) -> None:
            self._phi_review_panel = None
            self.review_btn.setEnabled(True)
            self._media_stack.removeWidget(panel)
            panel.deleteLater()
            if on_finished is not None:
                QTimer.singleShot(0, self, on_finished)
            if self.project is not panel.project:
                return
            if result == QDialog.DialogCode.Accepted:
                self.project.phi_review_confirmed = True
                self.tips_panel.refresh()
                self._mark_project_metadata_dirty()
                self.statusBar().showMessage(
                    "PHI review complete — recorded in the project and export report.", 6000
                )
            elif panel.stops:
                done = len(panel.progress_dict())
                self.statusBar().showMessage(
                    f"PHI review paused — {done} of {len(panel.stops)} sections reviewed. "
                    "Resume any time from Edit → Guided PHI Review.",
                    6000,
                )
        panel.seek_requested.connect(seek_section)
        panel.progress_changed.connect(save_progress)
        panel.finished.connect(finish)
        self._media_stack.addWidget(panel)
        self._media_stack.setCurrentWidget(panel)
        panel.seek_to_current()
        panel.jump_btn.setFocus()

    def _maybe_show_first_run_tutorial(self) -> None:
        self._maybe_prompt_storage_location()
        settings = QSettings("NeuroEdit", "Desktop")
        if settings.value("tutorial/seen", False, type=bool):
            return
        settings.setValue("tutorial/seen", True)
        reply = QMessageBox.question(
            self,
            "Welcome to NeuroEdit",
            "Would you like a quick tour of the main features? "
            "(You can also start it any time from Help → Tutorial.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.start_tutorial()

    # ── Project actions ───────────────────────────────────────────────────

    @staticmethod
    def _has_case_content(project: ProjectState) -> bool:
        return bool(
            project.clips or project.audio_tracks or project.slides
            or project.annotations or project.markers or project.transcript_segments
            or project.has_case_notes
        )

    def _is_unsaved_scratch_case(self) -> bool:
        """A non-empty project that lives only in the autosave folder."""
        return self.store.project_path.parent == default_project_root() and self._has_case_content(
            self.project
        )

    def _resolve_autosave_root_case(self) -> bool:
        """Before New Project reuses the autosave folder, make sure the case still
        sitting in its project.json is not overwritten unasked. True = go ahead."""
        root_file = default_project_root() / "project.json"
        if self.store.project_path == root_file or not root_file.exists():
            return True
        try:
            store, project = ProjectStore.open(root_file)
        except Exception:  # noqa: BLE001
            try:
                self._preserved_unreadable = ProjectStore.preserve_unreadable(root_file)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(
                    self, "Autosave folder unreadable",
                    f"The unreadable file {root_file} could not be moved aside ({exc}), "
                    "so a new project was not started.",
                )
                return False
            return True
        if not self._has_case_content(project):
            return True
        reply = QMessageBox.question(
            self,
            "Unsaved case in the autosave folder",
            "The autosave folder still holds an unsaved case, and a new project would "
            "replace it.\n\nOpen = open that case instead.  Discard = replace it.",
            QMessageBox.StandardButton.Open
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Open:
            self._activate_project(store, project)
            self._validate_loaded_project_media("Autosave restore")
            self._load_active_clip()
            self.refresh()
            self._update_title()
            return False
        return reply == QMessageBox.StandardButton.Discard

    def _new_project(self) -> None:
        root = default_project_root()
        if ProjectStore.has_newer_manifest(root / "project.json"):
            QMessageBox.warning(
                self, "Autosave folder contains a newer project",
                "Choose another location in File → Project Storage Location to start a new project.",
            )
            return
        if getattr(self, "_autosave_blocked_path", None) == self.store.project_path:
            QMessageBox.warning(
                self, "New Project unavailable",
                "The autosave file could not be read or moved aside. Use Save As first.",
            )
            return
        if self._is_unsaved_scratch_case() and not self._has_active_background_job():
            # Saving in place can never keep a scratch case (the new project
            # reuses its folder), so ask once regardless of the dirty flag.
            reply = QMessageBox.question(
                self,
                "Unsaved Case",
                "The current case exists only in the autosave folder and has not been saved. "
                "Save it before starting a new project?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
            )
            if reply == QMessageBox.StandardButton.Cancel:
                return
            if reply == QMessageBox.StandardButton.Save:
                self._save_project_as()
                if self._is_unsaved_scratch_case():
                    return  # Save As was cancelled or failed; keep the case open
        elif not self._confirm_project_replacement() or not self._resolve_autosave_root_case():
            return
        self._activate_project(ProjectStore.create(root), ProjectState())
        self._load_active_clip()
        self.refresh()
        self._update_title()

    def _open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open NeuroEdit Project",
            str(Path.home() / "Documents"),
            "NeuroEdit Project (project.json)",
        )
        if not path:
            return
        if not self._confirm_project_replacement():
            return
        load_start = time.perf_counter()
        try:
            store, project = ProjectStore.open(Path(path))
        except Exception as exc:
            QMessageBox.critical(self, "Open failed", str(exc))
            return
        self._activate_project(store, project)
        self._add_to_recent(Path(path))
        self._start_restored_media_check("Open project")
        self._log_project_load(load_start, "dialog")
        self.refresh()

    def _save_project(self) -> None:
        if self._save_in_progress:
            return
        self._flush_pending_edits()
        if (self.store.project_path.parent == default_project_root()
                or self.store.project_path == self._autosave_blocked_path
                or getattr(self.store, "is_read_only", False)):
            # Still in autosave location — prompt for a real save destination
            self._save_project_as()
            return
        self._save_in_place()

    # Set while Save As copies files; class default for windows built without __init__.
    _save_in_progress = False

    def _run_save_copy(self, jobs: list[project_copy.CopyJob]) -> bool:
        """Copy Save As files on a worker thread behind a progress dialog.
        True when done; False when cancelled. Copy errors are re-raised here."""
        if not jobs:
            return True
        progress = project_copy.CopyProgress()
        cancel = threading.Event()
        outcome: dict[str, BaseException | None] = {}

        def work() -> None:
            try:
                project_copy.copy_files(jobs, progress, cancel.is_set)
                outcome["error"] = None
            except BaseException as exc:  # noqa: BLE001 - reported on the UI thread
                outcome["error"] = exc

        dialog = QProgressDialog("Preparing to save…", "Cancel", 0, 1000, self)
        dialog.setWindowTitle("Saving Project")
        # Application-modal: no edits, no second save and no menu actions while
        # the project's files are being copied. Cancel still works.
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setMinimumDuration(0)
        bar = QProgressBar(dialog)  # setValue on the bar never spins a nested event loop
        bar.setRange(0, 1000)
        dialog.setBar(bar)

        def on_cancel() -> None:
            cancel.set()
            dialog.setLabelText("Cancelling…")

        dialog.canceled.connect(on_cancel)
        loop = QEventLoop(self)
        timer = QTimer(self)
        timer.setInterval(100)

        def refresh() -> None:
            if cancel.is_set():
                dialog.show()  # QProgressDialog hides itself on cancel; keep it up until the thread stops
            elif progress.count:
                total = max(progress.total_bytes, 1)
                bar.setValue(min(1000, progress.done_bytes * 1000 // total))
                verb = "Downloading from iCloud and copying" if progress.downloading else "Copying"
                dialog.setLabelText(
                    f"{verb} file {progress.index} of {progress.count}: {progress.current}\n"
                    f"{project_copy.format_bytes(progress.done_bytes)} of "
                    f"{project_copy.format_bytes(progress.total_bytes)}"
                )
            if not worker.is_alive():
                loop.quit()

        timer.timeout.connect(refresh)
        worker = threading.Thread(target=work, name="neuroedit-save-copy", daemon=True)
        self._save_in_progress = True
        try:
            dialog.show()
            worker.start()
            timer.start()
            if worker.is_alive():
                loop.exec()
            worker.join()
        finally:
            timer.stop()
            self._save_in_progress = False
            dialog.canceled.disconnect(on_cancel)
            dialog.close()
            dialog.deleteLater()
        error = outcome.get("error")
        if isinstance(error, project_copy.CopyCancelled):
            return False
        if error is not None:
            raise error
        if cancel.is_set():  # Cancel arrived after the worker's final check.
            for job in jobs:
                job.destination.unlink(missing_ok=True)
            return False
        return True

    @staticmethod
    def _remove_empty_save_folder(folder: Path, existed: bool) -> None:
        """After a cancelled or failed Save As, remove the empty folders it made.
        Never removes a file, or a folder that already existed."""
        if existed:
            return
        for sub in ("masks", "audio", "stills", MEDIA_DIR_NAME):
            try:
                (folder / sub).rmdir()
            except OSError:
                pass
        try:
            folder.rmdir()
        except OSError:
            pass

    def _save_in_place(self) -> None:
        self._finish_pending_autosave(wait=True)
        try:
            self.store.save(self.project)
            self.dirty = False
            self._autosave_snapshot = None
            self._update_title()
            self.statusBar().showMessage(f"Saved {self.store.project_path}", 3000)
        except Exception as exc:
            QMessageBox.critical(self, "Save failed", str(exc))

    def _ask_save_destination(self) -> Path | None:
        """One standard Save dialog: the typed name becomes the project folder
        (``<location>/<name>/project.json``), anywhere the user can write."""
        settings = QSettings("NeuroEdit", "Desktop")
        start_dir = Path(str(settings.value("storage/lastSaveParent", "") or ""))
        if not str(start_dir) or not start_dir.is_dir():
            start_dir = Path.home() / "Documents"
        name = (self.project.project_name or "Untitled Case").strip() or "Untitled Case"
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save Project As", str(start_dir / name), "",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not chosen:
            return None
        folder = Path(chosen)
        if folder.name == "project.json":  # picked an existing project's file
            folder = folder.parent
        if not folder.name.strip():
            return None
        settings.setValue("storage/lastSaveParent", str(folder.parent))
        return folder

    def _save_project_as(self) -> None:
        if self._save_in_progress:
            return
        self._finish_pending_autosave(wait=True)
        project_folder = self._ask_save_destination()
        if project_folder is None:
            return
        name = project_folder.name.strip()
        project_path = project_folder / "project.json"
        old_root = self.store.project_path.parent
        if ProjectStore.has_newer_manifest(project_path):
            QMessageBox.warning(
                self, "Choose another folder",
                "This folder contains a newer project. Save the compatible copy elsewhere.",
            )
            return
        if project_path == self.store.project_path:
            self._save_in_place()
            return
        if project_path.exists():
            reply = QMessageBox.question(
                self,
                "Replace Existing Project?",
                f"{project_path} already exists. Replace it with this project?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        elif project_folder.is_dir() and any(project_folder.iterdir()):
            reply = QMessageBox.question(
                self,
                "Folder Not Empty",
                f"{project_folder} already exists and contains other files. "
                "Save the project inside it?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Save:
                return

        self._flush_pending_edits()
        if getattr(self, "_timeline_playing", False):
            self._toggle_play()  # don't decode video while copying it
        staged_project = copy.deepcopy(self.project)
        staged_project.project_name = name
        staged_project.loaded_schema_version = staged_project.schema_version
        folder_existed = project_folder.exists()
        copies: dict[Path, Path] = {}
        reserved: set[Path] = set()

        def plan_copy(source: Path, destination: Path) -> Path:
            if source not in copies:
                candidate = destination
                counter = 1
                while candidate in reserved or candidate.exists() or candidate.is_symlink():
                    counter += 1
                    candidate = destination.with_name(f"{counter}-{destination.name}")
                reserved.add(candidate)
                copies[source] = candidate
            return copies[source]

        try:
            # Plan first (validation only, fast), copy once in the background,
            # and write project.json last, so a failed save never leaves a
            # project file pointing at missing media.
            self._migrate_managed_assets(staged_project, old_root, project_folder, plan_copy)
            jobs = project_copy.plan_copies(list(copies.items()), exclusive=True)
            problem = project_copy.space_problem(jobs, project_folder)
            if problem:
                raise OSError(problem)
            staged_store = ProjectStore.create(project_folder)
            if not self._run_save_copy(jobs):
                self._remove_empty_save_folder(project_folder, folder_existed)
                self.statusBar().showMessage("Save cancelled. The project was not saved.", 5000)
                return
            try:
                history = (
                    self._migrate_history_payloads(self._undo_stack, old_root, project_folder, name, copies),
                    self._migrate_history_payloads(self._redo_stack, old_root, project_folder, name, copies),
                )
                staged_store.save(staged_project)
            except Exception:
                for job in jobs:
                    job.destination.unlink(missing_ok=True)
                raise
        except Exception as exc:
            self._remove_empty_save_folder(project_folder, folder_existed)
            QMessageBox.critical(self, "Save failed", str(exc))
            return
        self._activate_project(staged_store, staged_project, history=history)
        self._load_active_clip()  # _activate_project stopped the player; show the frame again
        self.refresh()
        self._update_title()
        self._add_to_recent(self.store.project_path)
        self.statusBar().showMessage(f"Saved {self.store.project_path}", 3000)
        self.project_name.blockSignals(True)
        self.project_name.setText(self.project.project_name)
        self.project_name.blockSignals(False)

    @staticmethod
    def _migrate_managed_assets(
        project: ProjectState, old_root: Path, new_root: Path,
        copy_file: Callable[[Path, Path], Path | None] | None = None,
    ) -> None:
        """Copy app-managed assets into Save As and rewrite their project paths.

        With ``copy_file``, nothing is copied here: it is called with each
        (source, destination) after validation and returns the planned path
        or None to keep the original path."""
        def migrate(path_str: str | None) -> str | None:
            if not path_str:
                return path_str
            source = Path(path_str)
            try:
                relative = source.relative_to(old_root)
            except ValueError:
                return path_str
            if not relative.parts or relative.parts[0] not in {"masks", "audio", "stills", MEDIA_DIR_NAME}:
                return path_str
            if ".." in relative.parts:
                raise ValueError(f"Invalid managed asset path: {source}")
            destination = new_root / relative
            # Project roots may themselves be aliases, but managed assets must
            # not traverse links within either selected root.
            for root in (old_root, new_root):
                current = root
                for part in relative.parts:
                    current = current / part
                    if current.is_symlink() or current.is_junction():
                        raise ValueError(f"Link in managed asset path: {current}")
            source_root = (old_root / relative.parts[0]).resolve()
            destination_root = (new_root / relative.parts[0]).resolve()
            if (not source.resolve().is_relative_to(source_root)
                    or not destination.resolve().is_relative_to(destination_root)):
                raise ValueError(f"Managed asset escapes its directory: {source}")
            if not source.is_file():
                return path_str
            if destination.exists() and source.samefile(destination):
                return str(destination)
            if source.stat().st_nlink > 1:
                raise ValueError(f"Hard-linked managed source: {source}")
            if destination.exists() and destination.stat().st_nlink > 1:
                raise ValueError(f"Hard-linked managed destination: {destination}")
            if copy_file is not None:
                return str(copy_file(source, destination) or source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            return str(destination)

        for annotation in project.annotations:
            annotation.mask_path = migrate(annotation.mask_path)
            for frame in annotation.mask_frames:
                frame["mask_path"] = migrate(str(frame.get("mask_path") or "")) or ""
        for slide in project.slides:
            slide.image_path = migrate(slide.image_path)
        for track in project.audio_tracks:
            track.path = migrate(track.path) or track.path
        for clip in project.clips:
            clip.path = migrate(clip.path) or clip.path  # MPG working copies

    def _add_to_recent(self, project_path: Path) -> None:
        settings = QSettings("NeuroEdit", "Desktop")
        recents: list[str] = settings.value("recentProjects", []) or []
        path_str = str(project_path)
        if path_str in recents:
            recents.remove(path_str)
        recents.insert(0, path_str)
        settings.setValue("recentProjects", recents[:8])
        self._rebuild_recent_menu()

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        settings = QSettings("NeuroEdit", "Desktop")
        recents: list[str] = settings.value("recentProjects", []) or []
        if not recents:
            placeholder = QAction("No Recent Projects", self)
            placeholder.setEnabled(False)
            self.recent_menu.addAction(placeholder)
            return
        for path_str in recents:
            p = Path(path_str)
            label = f"{p.parent.name}" if p.name == "project.json" else p.name
            action = QAction(label, self)
            action.setToolTip(path_str)
            action.triggered.connect(lambda _=False, ps=path_str: self._open_recent_project(ps))
            self.recent_menu.addAction(action)
        self.recent_menu.addSeparator()
        clear_action = QAction("Clear Recent Projects", self)
        clear_action.triggered.connect(self._clear_recent_projects)
        self.recent_menu.addAction(clear_action)

    def _open_recent_project(self, path_str: str) -> None:
        path = Path(path_str)
        if not path.exists():
            QMessageBox.warning(self, "Not Found", f"Project not found:\n{path_str}")
            settings = QSettings("NeuroEdit", "Desktop")
            recents: list[str] = settings.value("recentProjects", []) or []
            if path_str in recents:
                recents.remove(path_str)
            settings.setValue("recentProjects", recents)
            self._rebuild_recent_menu()
            return
        if not self._confirm_project_replacement():
            return
        load_start = time.perf_counter()
        try:
            store, project = ProjectStore.open(path)
        except Exception as exc:
            QMessageBox.critical(self, "Open failed", str(exc))
            return
        self._activate_project(store, project)
        self._add_to_recent(path)
        self._start_restored_media_check("Open recent project")
        self._log_project_load(load_start, "recent")
        self.refresh()

    def _log_project_load(self, start_perf: float, source: str) -> None:
        # PHI-safe by construction: counts and timing only, no names or paths.
        diagnostics.log(
            "project_load",
            duration_ms=(time.perf_counter() - start_perf) * 1000.0,
            source=source,
            clips=len(self.project.clips),
            audio=len(self.project.audio_tracks),
            slides=len(self.project.slides),
            annotations=len(self.project.annotations),
        )

    def _clear_recent_projects(self) -> None:
        QSettings("NeuroEdit", "Desktop").setValue("recentProjects", [])
        self._rebuild_recent_menu()

    def _open_project_library(self) -> None:
        dialog = ProjectLibraryDialog(self)
        dialog.project_selected.connect(self._open_recent_project)
        dialog.exec()

    def _update_title(self) -> None:
        prefix = "• " if self.dirty else ""
        read_only = " (Read-only)" if getattr(self.store, "is_read_only", False) else ""
        self.setWindowTitle(f"{prefix}NeuroEdit — {self.project.project_name}{read_only}")

    def _import_video(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add Video Files (Keep in Place)",
            str(Path.home() / "Movies"),
            "Video Files (*.mp4 *.mov *.m4v *.avi *.webm *.mpg *.mpeg);;All Files (*)",
        )
        if not paths:
            return
        self._import_media_files([Path(path) for path in paths])

    def _link_video_folder(self) -> None:
        start = getattr(self.media_panel, "_root_path", Path.home() / "Movies")
        folder = QFileDialog.getExistingDirectory(
            self,
            "Link Video Folder (Keep Files in Place)",
            str(start),
        )
        if not folder:
            return
        folder_path = Path(folder)
        self.media_panel.set_root_path(folder_path)
        try:
            paths = sorted(
                (
                    path
                    for path in folder_path.iterdir()
                    if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
                ),
                key=lambda path: path.name.casefold(),
            )
        except OSError as exc:
            QMessageBox.warning(
                self,
                "Link Video Folder",
                f"Could not read the selected folder:\n{exc}",
            )
            return
        if not paths:
            QMessageBox.information(
                self,
                "Link Video Folder",
                "No supported video files were found directly in that folder.",
            )
            return
        self._import_media_files(paths)
        self.statusBar().showMessage(
            f"Linked {len(paths)} video(s) in place from {folder_path}", 6000
        )

    def _import_image(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Import Image",
            str(Path.home() / "Pictures"),
            "Image Files (*.png *.jpg *.jpeg *.heic *.bmp *.webp);;All Files (*)",
        )
        if not paths:
            return
        self._import_media_files([Path(path) for path in paths])

    def _add_video_clip(self, video_path: Path):
        with diagnostics.timed("media_probe"):
            probe = probe_video(video_path)
        if probe is None:
            self.statusBar().showMessage(f"Could not read {video_path.name}.", 5000)
            return None
        return self.project.add_clip(video_path, probe.duration, probe.width, probe.height)

    def _import_media_file(self, path: str) -> None:
        self._import_media_files([Path(path)])

    def _import_media_files(self, paths: list[Path], at: float | None = None) -> None:
        """Import `paths` in order at timeline time `at` (default: the playhead
        now), moved to the nearest storyline edge when the import finishes."""
        if getattr(self, "_import_thread", None) is not None:
            self.statusBar().showMessage("An import is already in progress.", 5000)
            return
        videos = [path for path in paths if path.suffix.lower() in VIDEO_EXTENSIONS]
        self._import_cancel_requested = False
        self._import_paths = paths
        self._import_at = self.project.current_time if at is None else at
        self._import_project = self.project
        self._import_store = self.store
        self._import_snapshot = self._snapshot_payload(self._snapshot())
        if not videos:
            self._finish_media_import([], False)
            return
        steps = MediaImportWorker.PROGRESS_STEPS
        progress = QProgressDialog("Reading video metadata...", "Cancel", 0, len(videos) * steps, self)
        # Window-modal: edits during the import would discard it, so block them.
        # The dialog's own Cancel button still works.
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        bar = QProgressBar(progress)
        bar.setRange(0, len(videos) * steps)
        bar.setValue(0)
        progress.setBar(bar)
        self._import_progress = progress
        thread = QThread(self)
        media_dir = self.store.project_path.parent / MEDIA_DIR_NAME

        def convert(path, **kwargs):
            # Looked up at call time so tests can substitute the converter.
            return convert_to_working_copy(path, media_dir, **kwargs)

        worker = MediaImportWorker(videos, probe_video, convert)
        self._import_thread, self._import_worker = thread, worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        progress.canceled.connect(self._cancel_media_import)
        # QProgressDialog.setValue processes nested events in modal mode. The
        # import could complete or cancel while that callback is still running.
        worker.progress.connect(bar.setValue)
        worker.status.connect(progress.setLabelText)
        worker.finished.connect(self._finish_media_import)
        worker.finished.connect(thread.quit)
        thread.finished.connect(self._media_import_thread_finished)
        progress.show()
        thread.start()

    def _cancel_media_import(self) -> None:
        # The worker may already have emitted its result. Track late cancellation
        # on the GUI thread without retaining a lambda tied to a dying QObject.
        self._import_cancel_requested = True
        worker = getattr(self, "_import_worker", None)
        if worker is not None:
            worker.cancel()

    def _media_import_thread_finished(self) -> None:
        thread = self._import_thread
        thread.wait()  # finished may precede native thread-local cleanup
        self._import_thread = None
        self._import_worker = None  # destroys the worker here, not on its own thread
        thread.deleteLater()

    def _finish_media_import(self, results, cancelled: bool) -> None:
        was_cancelled = cancelled or self._import_cancel_requested
        progress = getattr(self, "_import_progress", None)
        if progress is not None:
            # Finishing an import must not emit a user cancellation.
            progress.hide()
            progress.deleteLater()
            self._import_progress = None
        metadata = dict(results)
        # Working copies this run made; any that do not end up in the project
        # are deleted (they hold patient footage and nobody would find them).
        # From the list, not the dict: the same file twice in one batch reuses
        # the first copy, and its entry must not hide that the copy is new.
        unused_copies = {entry[2] for _path, entry in results if len(entry) > 3 and entry[3]}
        if (was_cancelled
                or getattr(self, "_closing", False) or self.project is not self._import_project
                or self.store is not self._import_store
                or self._snapshot_payload(self._snapshot()) != self._import_snapshot):
            self._delete_working_copies(unused_copies)
            self.statusBar().showMessage("Import cancelled or project changed; no files added.", 5000)
            return
        failures = []
        new_clips = []
        converted = 0
        for path in self._import_paths:
            suffix = path.suffix.lower()
            if suffix in VIDEO_EXTENSIONS:
                probe, signature, media_path, _created, error = metadata.get(
                    path, (None, None, path, False, None)
                )
                if probe is not None and signature == MediaImportWorker._file_signature(media_path):
                    clip = self.project.make_clip(media_path, probe.duration, probe.width, probe.height)
                    new_clips.append(clip)
                    if media_path != path:
                        clip.name = path.stem  # keep the name the user knows
                        converted += 1
                        unused_copies.discard(media_path)
                    self._media_problem_cache[(clip.media_type, clip.path, *signature)] = probe
                else:
                    failures.append(f"{path.name} ({error})" if error else path.name)
            elif suffix in IMAGE_EXTENSIONS:
                image = _read_upright_image(path)
                if image.isNull():
                    failures.append(path.name)
                else:
                    new_clips.append(self.project.make_image_clip(path, image.width(), image.height()))
            else:
                failures.append(path.name)
        self._delete_working_copies(unused_copies)
        if new_clips:
            point = self.project.slide_insert_point(self._import_at, boundaries_only=True)
            point = self.project.insert_clips_at(point, new_clips)
            end = max(clip.start_time + clip.display_duration for clip in self.project.clips)
            total = sum(clip.display_duration for clip in new_clips)
            self.project.active_clip_id = new_clips[0].id
            self.project.current_time = point
            self._invalidate_project_end_time()
            self._load_active_clip()
            self._mark_dirty(review_relevant=True)
            self.timeline.scroll.horizontalScrollBar().setValue(
                max(0, int(point * self.project.zoom) - 150)
            )
            if point <= 1e-9:
                where = "at the start"
            elif abs(point + total - end) <= 1e-6:
                where = "at the end"
            else:
                where = f"at {format_time(point)}"
            count = len(new_clips)
            added = f"Added {count} clip{'s' if count != 1 else ''} {where}"
        else:
            added = ""
        if converted:
            # One message: the placement and the MPG note must not overwrite each other.
            note = (
                f"Converted {converted} MPG file(s) to a working copy in the project's "
                "media folder. The original files were not changed."
            )
            self.statusBar().showMessage(f"{added}. {note}" if added else note, 8000)
        elif added:
            self.statusBar().showMessage(added, 5000)
        if failures:
            QMessageBox.warning(self, "Import Media", "Could not import: " + ", ".join(failures))

    @staticmethod
    def _delete_working_copies(paths) -> None:
        for path in paths:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass

    def _relink_media(self) -> None:
        # Each entry represents one project reference, including split clips.
        references = []
        for clip in self.project.clips:
            if self._cached_clip_media_problem(clip):
                references.append((f"Clip: {clip.name} [{clip.id}]", clip, "clip"))
        for track in self.project.audio_tracks:
            if not Path(track.path).is_file():
                references.append((f"Audio: {track.name} [{track.id}]", track, "audio"))
        for slide in self.project.slides:
            if slide.image_path and not Path(slide.image_path).is_file():
                references.append((f"Slide image: {slide.title} [{slide.id}]", slide, "slide"))
        if not references:
            QMessageBox.information(self, "Relink Media", "No unavailable media references found.")
            return
        label, accepted = QInputDialog.getItem(
            self, "Relink Media", "Choose one unavailable reference to repair:",
            [item[0] for item in references], 0, False,
        )
        if not accepted:
            return
        _, item, kind = next(entry for entry in references if entry[0] == label)
        path, _ = QFileDialog.getOpenFileName(self, "Choose Replacement Media")
        if not path:
            return
        problem = self._relink_reference(item, kind, Path(path))
        if problem:
            QMessageBox.warning(self, "Relink Media", problem)

    def _relink_reference(self, item, kind: str, path: Path) -> str | None:
        if not path.is_file():
            return "The replacement file is unavailable."
        if kind == "clip" and item.media_type == "video":
            if path.suffix.lower() not in VIDEO_EXTENSIONS:
                return "Choose a supported video file."
            if needs_conversion(path):
                return (
                    "MPG files are converted to a working copy when they are added. "
                    "Use Add Video Files to add it, or relink to an MP4, MOV, M4V, AVI, or WebM file."
                )
            probe = probe_video(path)
            required = max(item.trim_end, item.effective_source_out_limit, item.source_out_limit or 0)
            if probe is None or not probe.covers(required):
                return "The replacement video is unreadable or shorter than the clip's source bounds."
            if item.source_out_limit is None:
                item.source_out_limit = item.effective_source_out_limit
            item.path = str(path)
            item.duration, item.width, item.height = probe.duration, probe.width, probe.height
            item.thumbnail_path = None
        elif kind == "audio":
            if path.suffix.lower() not in {".wav", ".mp3", ".m4a", ".aac", ".aiff", ".caf"}:
                return "Choose a supported audio file."
            duration = self.audio_panel._probe_audio_duration(path)
            if not math.isfinite(duration) or duration <= 0 or duration + 0.01 < item.duration:
                return "The replacement audio is unreadable or shorter than the track."
            item.path = str(path)
        else:
            if path.suffix.lower() not in IMAGE_EXTENSIONS:
                return "Choose a supported image file."
            image = _read_upright_image(path)
            if image.isNull():
                return "The replacement image could not be read."
            if kind == "slide":
                item.image_path = str(path)
            else:
                item.path = str(path)
                item.width, item.height = image.width(), image.height()
                item.thumbnail_path = None
        self._media_problem_cache.clear()
        self._media_stat_cache.clear()
        self._media_warnings_shown.clear()
        if kind == "clip" and self.project.active_clip_id is None:
            self.project.active_clip_id = item.id
        self._load_active_clip()
        self._mark_dirty(review_relevant=True)
        return None

    @staticmethod
    def _dropped_media_paths(mime_data: QMimeData) -> list[Path]:
        if not mime_data.hasUrls():
            return []
        supported = VIDEO_EXTENSIONS | IMAGE_EXTENSIONS
        return [
            path
            for url in mime_data.urls()
            if url.isLocalFile()
            and (path := Path(url.toLocalFile())).is_file()
            and path.suffix.lower() in supported
        ]

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if self._dropped_media_paths(event.mimeData()):
            event.acceptProposedAction()
            self.video_view.set_drop_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.video_view.set_drop_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self.video_view.set_drop_active(False)
        paths = self._dropped_media_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        drop_time = self._timeline_time_at_drop(event.position().toPoint())
        if drop_time is None:
            self._import_media_files(paths)
        else:
            self._import_media_files(paths, at=drop_time)
        event.acceptProposedAction()

    def _timeline_time_at_drop(self, pos: QPoint) -> float | None:
        """Timeline time under a drop at window position `pos`, or None when
        the drop is not over the timeline's clip area."""
        viewport = self.timeline.scroll.viewport()
        local = viewport.mapFrom(self, pos)
        if not viewport.rect().contains(local):
            return None
        canvas_x = self.timeline.canvas.mapFrom(self, pos).x()
        label_w = self.timeline.canvas.LABEL_W
        if canvas_x < label_w:
            return None
        return (canvas_x - label_w) / max(1.0, self.project.zoom)

    def _select_media_clip(self, clip_id: str) -> None:
        clip = next((candidate for candidate in self.project.clips if candidate.id == clip_id), None)
        if clip is None:
            return
        self._seek_global(clip.start_time)
        scroll_x = max(0, int(clip.start_time * self.project.zoom) - 150)
        self.timeline.scroll.horizontalScrollBar().setValue(scroll_x)

    def _timeline_item_activated(self, kind: str, item_id: str) -> None:
        if kind == "clip":
            clip = next((c for c in self.project.clips if c.id == item_id), None)
            if clip:
                self._seek_global(clip.start_time)
                scroll_x = max(0, int(clip.start_time * self.project.zoom) - 150)
                self.timeline.scroll.horizontalScrollBar().setValue(scroll_x)
        elif kind == "slide":
            slide = next((s for s in self.project.slides if s.id == item_id), None)
            if slide:
                self._set_panel("slides")
                self._seek_global(slide.start_time)
                self.slides_panel.select_slide(item_id)
        elif kind == "audio":
            track = next((t for t in self.project.audio_tracks if t.id == item_id), None)
            if track:
                self._set_panel("audio")
                self._seek_global(track.start_time)
                self.audio_panel.select_track(item_id)
        elif kind == "annotation":
            annotation = self._find_annotation(item_id)
            if annotation:
                self.project.selected_annotation_id = annotation.id
                self._set_panel("labels")
                self._seek_global(annotation.frame_time)
                self.labels_panel.set_selected_annotation(annotation.id)
        elif kind == "marker":
            marker = next((m for m in self.project.markers if m.id == item_id), None)
            if marker:
                self._seek_global(marker.time)

    def _take_still(self) -> None:
        duration = 5.0
        time_s = self.project.current_time
        still_path = self._render_current_still(time_s)
        if still_path is None:
            return

        # Never inside another inserted slide: the still would overlap it.
        time_s = self.project.outside_inserted_slides(time_s)
        time_s = self.project.insert_gap(time_s, duration)
        slide = Slide(
            id=new_id(),
            title="",
            image_path=str(still_path),
            duration=duration,
            start_time=time_s,
            background="#000000",
            text_color="#ffffff",
            font_size=20,
            insert=True,
        )
        self.project.slides.append(slide)
        self._invalidate_project_end_time()
        self.project.duration = self._project_end_time()
        self.project.active_panel = "slides"
        self._seek_global(time_s)
        self._mark_dirty(review_relevant=True)
        self.statusBar().showMessage(f"Inserted still slide at {format_time(time_s)}", 3000)

    def _render_current_still(self, time_s: float) -> Path | None:
        from neuroedit_desktop.exporter import ExportSettings, ProjectExporter

        width, height = self._current_frame_size()
        still_dir = self.store.project_path.parent / "stills"
        still_dir.mkdir(parents=True, exist_ok=True)
        still_path = still_dir / f"still_{int(time.time() * 1000)}.png"
        snapshot = ProjectState.from_dict(self.project.to_dict())
        renderer = ProjectExporter(
            snapshot,
            ExportSettings(still_path.with_suffix(".mp4"), width, height, 1, 20, "Still"),
        )
        try:
            frame = renderer._render_frame(time_s)
            image = QImage(
                frame.data,
                width,
                height,
                int(frame.strides[0]),
                QImage.Format.Format_RGB888,
            ).copy()
            if not image.save(str(still_path)):
                QMessageBox.warning(self, "Take Still", "Could not save the still image.")
                return None
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Take Still", f"Could not capture still: {exc}")
            return None
        finally:
            renderer._release_captures()
        return still_path

    def _current_frame_size(self) -> tuple[int, int]:
        clip = self._clip_at_time(self.project.current_time) or self.project.active_clip
        if clip is not None:
            return max(1, clip.width or 1920), max(1, clip.height or 1080)
        return 1920, 1080

    def _insert_timeline_gap(self, time_s: float, duration: float) -> None:
        self.project.insert_gap(time_s, duration)

    def _split_clip_for_gap(self, clip: VideoClip, time_s: float, gap_duration: float) -> None:
        self.project.split_clip_for_gap(clip, time_s, gap_duration)

    @staticmethod
    def _probe_source(clip: VideoClip) -> VideoProbe | str | None:
        path = Path(clip.path)
        if not path.is_file():
            return "file is missing"
        if clip.media_type == "image":
            return "image could not be read" if QImage(str(path)).isNull() else None
        return probe_video(path) or "video could not be read"

    @staticmethod
    def _clip_media_problem(clip: VideoClip, probe: VideoProbe | str | None) -> str | None:
        # Split clips share a probe, but may have different saved trim points.
        if isinstance(probe, VideoProbe):
            return None if probe.covers(clip.trim_end) else "video ends before the saved trim point"
        return probe

    def _cached_clip_media_problem(self, clip: VideoClip) -> str | None:
        now = time.monotonic()
        source = (clip.media_type, clip.path)
        checked = self._media_stat_cache.get(source)
        if checked is not None and 0 <= now - checked[0] < _MEDIA_STAT_TTL:
            key = checked[1]
        else:
            path = Path(clip.path)
            try:
                stat = path.stat()
                key = (*source, stat.st_mtime_ns, stat.st_size)
            except FileNotFoundError:
                key = (*source, -1, -1)
            self._media_stat_cache[source] = (now, key)
        if key not in self._media_problem_cache:
            self._media_problem_cache[key] = self._probe_source(clip)
        return self._clip_media_problem(clip, self._media_problem_cache[key])

    def _validate_loaded_project_media(self, context: str) -> None:
        problems: list[tuple[VideoClip, str]] = []
        for clip in self.project.clips:
            problem = self._cached_clip_media_problem(clip)
            if problem is not None:
                problems.append((clip, problem))
        self._report_loaded_project_media(context, problems)

    def _cancel_restored_media_check(self) -> None:
        cancel = getattr(self, "_startup_media_cancel", None)
        if cancel is not None:
            cancel.set()
        timer = getattr(self, "_startup_media_timer", None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        self._startup_media_cancel = None
        self._startup_media_timer = None
        self._pending_media_checks = set()

    def _media_check_pending(self, clip: VideoClip) -> bool:
        return (clip.media_type, clip.path) in getattr(self, "_pending_media_checks", ())

    def _start_restored_media_check(self, context: str) -> None:
        """Check restored sources without waiting on disks or codecs on the UI thread."""
        self._cancel_restored_media_check()
        if not self.project.clips:
            self._load_active_clip()
            return
        self.player.setSource(QUrl())
        self.video_view.show_black()
        self.audio.setVolume(self.project.volume)
        project, store = self.project, self.store
        sources = {(clip.media_type, clip.path): copy.copy(clip) for clip in project.clips}
        preview = self._clip_at_time(project.current_time)
        preview_source = (preview.media_type, preview.path) if preview else None
        self._pending_media_checks = set(sources)
        if preview_source is None:
            self._seek_global(project.current_time)
        check = self._probe_source
        results = SimpleQueue()
        cancel = self._startup_media_cancel = threading.Event()
        timer = self._startup_media_timer = QTimer(self)
        checked = {}

        def probe(source: tuple[str, str]) -> None:
            clip = sources[source]
            signature = (-1, -1)
            try:
                signature = MediaImportWorker._file_signature(Path(clip.path))
                result = check(clip)
            except Exception:  # noqa: BLE001 - report a failed probe as unavailable media
                result = "file could not be checked"
            results.put((source, signature, result))

        def scan() -> None:
            # The first OpenCV load competes with the window for the system
            # loader, so let a newly shown window paint before starting it.
            if "cv2" not in sys.modules and cancel.wait(0.15):
                return
            with diagnostics.timed("startup_media_check", sources=len(sources)):
                if preview_source is not None and not cancel.is_set():
                    probe(preview_source)
                if cancel.is_set():
                    return
                # Limit simultaneous decoder opens. Keep the preview first and
                # use daemon threads so an offline drive cannot hold up quit.
                pending = SimpleQueue()
                for source in sources:
                    if source != preview_source:
                        pending.put(source)

                def drain() -> None:
                    while not cancel.is_set():
                        try:
                            source = pending.get_nowait()
                        except Empty:
                            return
                        probe(source)

                workers = [threading.Thread(target=drain, daemon=True)
                           for _ in range(1, min(3, pending.qsize()))]
                for worker in workers:
                    worker.start()
                drain()
                for worker in workers:
                    worker.join()

        def poll() -> None:
            if cancel.is_set() or self.store is not store:
                timer.stop()
                return
            if results.empty():
                return
            project = self.project  # undo may replace the model during the scan
            current_sources = {(clip.media_type, clip.path) for clip in project.clips}
            while True:
                try:
                    source, signature, probe = results.get_nowait()
                except Empty:
                    break
                checked[source] = probe
                self._pending_media_checks.discard(source)
                if source not in current_sources:
                    continue
                key = (*source, *signature)
                self._media_problem_cache.setdefault(key, probe)
                _, latest_key = self._media_stat_cache.setdefault(source, (time.monotonic(), key))
                checked[source] = self._media_problem_cache.get(latest_key, probe)
                if self._scrub_project is None:
                    active = self._clip_at_time(project.current_time)
                    if active is not None and (active.media_type, active.path) == source:
                        self.audio.setMuted(project.is_muted)
                        if self._timeline_playing:
                            self._sync_player_to_timeline(play=True)
                        else:
                            self._seek_global(project.current_time)
            if len(checked) < len(sources):
                return
            self._cancel_restored_media_check()
            problems = [
                (clip, problem) for clip in project.clips
                if (probe := checked.get((clip.media_type, clip.path))) is not None
                and (problem := self._clip_media_problem(clip, probe)) is not None
            ]
            self._report_loaded_project_media(context, problems)

        timer.timeout.connect(poll)
        timer.start(30)
        threading.Thread(target=scan, name="neuroedit-startup-media", daemon=True).start()

    def _report_loaded_project_media(self, context: str, problems: list[tuple[VideoClip, str]]) -> None:
        bad_ids = {clip.id for clip, _problem in problems}
        if self.project.active_clip_id in bad_ids:
            replacement = next((clip for clip in self.project.clips if clip.id not in bad_ids), None)
            self.project.active_clip_id = replacement.id if replacement else None

        if not problems:
            return

        key = f"{self.store.project_path}:{','.join(sorted(bad_ids))}"
        if key in self._media_warnings_shown:
            return
        self._media_warnings_shown.add(key)

        lines = [f"{clip.name}: {problem}" for clip, problem in problems[:8]]
        extra = len(problems) - len(lines)
        if extra > 0:
            lines.append(f"...and {extra} more")
        QMessageBox.warning(
            self,
            "Media unavailable",
            f"{context} found media that cannot be loaded.\n\n"
            + "\n".join(lines)
            + "\n\nThose clips remain in the project. Restore the files or use File → Relink Unavailable Media to repair a reference.",
        )
        self.statusBar().showMessage(f"{len(problems)} media item(s) unavailable", 6000)

    def _load_active_clip(self) -> None:
        clip = self.project.active_clip
        if not clip:
            self.player.stop()
            self.video_view.set_image(None)
            return
        if self._media_check_pending(clip):
            return
        problem = self._cached_clip_media_problem(clip)
        if problem is not None:
            self.player.stop()
            self.player.setSource(QUrl())
            self.video_view.set_image(None)
            self.statusBar().showMessage(f"Cannot load {clip.name}: {problem}", 6000)
            return
        if clip.media_type == "image":
            # Image clips bypass the media player entirely.
            self.player.stop()
            self.player.setSource(QUrl())
            self.video_view.set_image(clip.path)
        else:
            self.video_view.set_image(None)
            self.player.setPlaybackRate(self.project.playback_rate * clip.effective_speed)
            self.audio.setMuted(self.project.is_muted)
            self.audio.setVolume(self.project.volume)
        self._seek_global(self.project.current_time)

    def _clip_at_time(self, time_s: float):
        return self.project.clip_at_time(time_s)

    def _slide_at_time(self, time_s: float):
        for slide in reversed(self.project.slides):
            if slide.start_time <= time_s < slide.start_time + max(0.1, slide.duration):
                return slide
        return None

    # ── Settings changes ──────────────────────────────────────────────────

    def _project_name_changed(self) -> None:
        self.project.project_name = self.project_name.text().strip() or "Untitled Case"
        self._mark_dirty()

    def _video_type_changed(self) -> None:
        self.project.video_type = self.tips_panel.video_type.currentData()
        self._mark_dirty()

    def _set_tool(self, tool: str) -> None:
        self.project.active_tool = tool
        if tool == "sam":
            self.project.active_panel = "sam"
        self._mark_dirty(history=False)

    def _set_panel(self, panel: PanelType) -> None:
        self._flush_pending_edits()
        self.project.active_panel = panel
        diagnostics.log("panel_switch", panel=panel)
        self._mark_dirty(history=False)

    def _toggle_diagnostics(self, checked: bool) -> None:
        diagnostics.set_enabled(checked)
        QSettings("NeuroEdit", "Desktop").setValue("diagnostics/enabled", checked)
        self.reveal_diagnostics_action.setEnabled(checked)
        if checked:
            self.statusBar().showMessage(
                f"Performance diagnostics on — logging to {diagnostics.log_path()}", 8000
            )
        else:
            self.statusBar().showMessage("Performance diagnostics off", 4000)

    # Draw-tool settings are transient UI state (see _TRANSIENT_SNAPSHOT_KEYS):
    # mark dirty for autosave, but never create or clobber undo history.

    def _set_color_from_swatch(self, color: str) -> None:
        self.project.draw_color = color
        self._mark_dirty(history=False)

    def _choose_color(self) -> None:
        color = QColorDialog.getColor(QColor(self.project.draw_color), self, "Annotation Color")
        if color.isValid():
            self.project.draw_color = color.name()
            self._mark_dirty(history=False)

    def _label_changed(self, value: str) -> None:
        self.project.draw_label = value
        preset_color = next((color for label, color in ANATOMY_PRESETS if label == value), None)
        if preset_color is not None:
            self.project.draw_color = preset_color
            self.project.active_tool = "arrow"
        self._mark_dirty(history=False)

    def _apply_label_preset(self, label: str, color: str) -> None:
        self.project.draw_label = label
        self.project.draw_color = color
        self.project.active_tool = "arrow"
        self.project.active_panel = "labels"
        self._mark_dirty(history=False)

    def _width_changed(self, value: int) -> None:
        self.project.draw_width = value
        self.width_label.setText(f"{value}px")
        self._mark_dirty(history=False)

    # ── Playback ──────────────────────────────────────────────────────────

    def _toggle_play(self) -> None:
        if self._timeline_playing or self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._timeline_playing = False
            self.timeline_clock.stop()
            self.player.pause()
            self.audio_preview.sync(self.project, False)
            self.play_button.setText("▶")
        else:
            self._timeline_playing = True
            self._last_timeline_tick = time.monotonic()
            self.timeline_clock.start()
            self._sync_player_to_timeline(play=True)
            self.play_button.setText("⏸")

    def _refresh_preview_speed(self) -> None:
        speed = self.project.playback_rate
        self.speed_btn.setText(f"{speed:g}×")
        self.speed_btn.setAccessibleName(f"Preview speed, {speed:g} times")
        for action in self.speed_btn.menu().actions():
            action.setChecked(action.data() == speed)

    def _step_preview_speed(self, direction: int) -> None:
        current = self.project.playback_rate
        speeds = CLIP_SPEEDS if direction > 0 else reversed(CLIP_SPEEDS)
        for speed in speeds:
            if (speed - current) * direction > 0:
                self._set_preview_speed(speed)
                break

    def _set_preview_speed(self, speed: float) -> None:
        self.project.playback_rate = speed
        self._refresh_preview_speed()
        clip = self._clip_at_time(self.project.current_time)
        self.player.setPlaybackRate(self.project.playback_rate * (clip.effective_speed if clip else 1.0))
        self.audio_preview.sync(self.project, self._timeline_playing)
        self._mark_project_metadata_dirty()

    def _step_frame(self, direction: int) -> None:
        current = self.project.current_time
        # At a cut, stepping left uses the clip immediately before it.
        sample = max(0.0, current - 1e-7) if direction < 0 else current
        clip = self._clip_at_time(sample)
        slide = self._slide_at_time(sample)
        fps = (
            source_fps(Path(clip.path))
            if clip and clip.media_type == "video" and (slide is None or slide.overlay)
            else None
        )
        if fps is None or not math.isfinite(fps) or fps <= 0:
            self._seek_global(current + direction / 30)
            return
        source_frame = clip.source_time_at(current) * fps
        if direction > 0:
            frame = math.floor(source_frame + 1e-6) + 1
        else:
            frame = math.ceil(source_frame - 1e-6) - 1
        self._seek_global(
            clip.timeline_time_at(min(clip.trim_end, max(clip.trim_start, frame / fps)))
        )

    def _scrub_target_at(self, time_s: float) -> ScrubTarget | None:
        clip = self._clip_at_time(time_s)
        slide = self._slide_at_time(time_s)
        if clip is None or clip.media_type == "image" or (slide is not None and not slide.overlay):
            return None
        source_ms = round(clip.source_time_at(time_s) * 1000)
        return ScrubTarget(clip.id, clip.path, clip.start_time, clip.trim_start, clip.trim_end,
                           source_ms, clip.effective_speed)

    def _can_show_scrub_frame(
        self, frame: ScrubFrame | None, target: ScrubTarget | None, requested_time: float,
    ) -> bool:
        if frame is None or target is None or frame.target.clip_key != target.clip_key:
            return False
        source_time = frame.source_ms / 1000
        if not target.trim_start <= source_time < target.trim_end:
            return False
        frame_time = target.timeline_time_at(source_time)
        actual = self._scrub_target_at(frame_time)
        if actual is None or actual.clip_key != target.clip_key:
            return False
        # The annotation item paints at requested time. Never reuse a raw
        # frame whose timed redactions are different from that paint state.
        return all(ann.is_visible_at(frame_time) == ann.is_visible_at(requested_time)
                   for ann in self.project.annotations if ann.type == "redact")

    def _preview_scrub(self, time_s: float) -> None:
        if self._scrub_project is not self.project:
            self._cancel_scrub_preview()
            self._scrub_project = self.project
            self._scrub_resume_play = self._timeline_playing
            self._timeline_playing = False
            self.timeline_clock.stop()
            self.player.pause()
            self.audio_preview.stop()
            self._pending_seek_ms = None
            self._pending_play = False
            self._clear_cue(release=True)

        previous_time = self.project.current_time
        self.project.duration = self._project_end_time()
        self.project.current_time = max(0.0, min(time_s, self.project.duration))
        target = self._scrub_target_at(self.project.current_time)
        self._scrub_target = target
        if target is None:
            self._scrub_frame = None
            clip = self._clip_at_time(self.project.current_time)
            slide = self._slide_at_time(self.project.current_time)
            still = clip.path if (clip is not None and clip.media_type == "image"
                                  and (slide is None or slide.overlay)) else None
            if still is None or still != self._scrub_still:
                self.video_view.show_scrub_frame(None)
                if still is not None:
                    image = _read_upright_image(Path(still))
                    if not image.isNull():
                        self.video_view.show_scrub_frame(image)
            self._scrub_still = still
        else:
            self._scrub_still = None
            if not self._can_show_scrub_frame(self._scrub_frame, target, self.project.current_time):
                self._scrub_frame = None
                self.video_view.show_scrub_frame(None)
            if self._scrub_decoder is None:
                self._scrub_decoder = ScrubDecoder()
                self._scrub_frame_timer.start()
            self._scrub_decoder.request(target)
        self.timeline.refresh_playhead(previous_time)
        self.video_view.update_annotations()

    def _poll_scrub_frame(self) -> None:
        if self._scrub_project is not self.project:
            self._cancel_scrub_preview()
            return
        if self._scrub_decoder is None:
            return
        frame = self._scrub_decoder.take()
        if frame is not None and self._can_show_scrub_frame(frame, self._scrub_target, self.project.current_time):
            self._scrub_frame = frame
            self.video_view.show_scrub_frame(frame.image, frame.size)

    def _stop_scrub_decoder(self) -> None:
        self._scrub_frame_timer.stop()
        if self._scrub_decoder is not None:
            self._scrub_decoder.close()
            self._scrub_decoder = None
        self._scrub_project = None
        self._scrub_frame = None
        self._scrub_target = None
        self._scrub_still = None
        self._scrub_resume_play = False

    def _cancel_scrub_preview(self) -> None:
        if getattr(self, "_scrub_frame_timer", None) is None:
            return
        self._stop_scrub_decoder()
        self.video_view.clear_scrub_frame()

    def _settle_cancelled_scrub(self) -> None:
        if self._scrub_project is self.project and not getattr(self, "_closing", False):
            self._finish_scrub(self.project.current_time)

    def _on_scrub_seek_failed(self) -> None:
        self._timeline_playing = False
        self._pending_seek_ms = None
        self._pending_play = False
        self.timeline_clock.stop()
        self.player.pause()
        self.audio_preview.stop()
        self.play_button.setText("▶")
        self.statusBar().showMessage("The viewer could not display the requested frame. Try seeking again.", 5000)

    def _finish_scrub(self, time_s: float) -> None:
        time_s = max(0.0, min(time_s, self._project_end_time()))
        target = self._scrub_target_at(time_s)
        if target is None:
            self.video_view.clear_scrub_frame()
        elif not self._can_show_scrub_frame(self._scrub_frame, target, time_s):
            self.video_view.show_scrub_frame(None)
        resume = self._scrub_resume_play
        self._stop_scrub_decoder()
        self._timeline_playing = resume
        self._seek_global(time_s, preserve_scrub_frame=True)
        if resume:
            self.timeline_clock.start()

    def _seek_global(self, time_s: float, *, preserve_scrub_frame: bool = False) -> None:
        if getattr(self, "_scrub_project", None) is not None:
            self._stop_scrub_decoder()
        if not preserve_scrub_frame and getattr(self.video_view, "showing_scrub_frame", False):
            self.video_view.show_scrub_frame(None)
        previous_time = self.project.current_time
        previous_clip = self.project.active_clip_id
        previous_duration = self.project.duration
        self.project.duration = self._project_end_time()
        time_s = max(0.0, min(time_s, self.project.duration))
        self.project.current_time = time_s
        self._sync_player_to_timeline(play=self._timeline_playing, exact_seek=True)
        if self._timeline_playing:
            self._last_timeline_tick = time.monotonic()
        self.audio_preview.sync(self.project, self._timeline_playing and self._pending_seek_ms is None, seek=True)
        self._refresh_timeline_playhead(previous_time, previous_clip, previous_duration)
        self.video_view.update_annotations()

    def _refresh_timeline_playhead(
        self, previous_time: float, previous_clip: str | None, previous_duration: float,
    ) -> None:
        if previous_clip != self.project.active_clip_id:
            self.media_panel.select_current()
        if previous_clip != self.project.active_clip_id or previous_duration != self.project.duration:
            self.timeline.refresh()
        else:
            self.timeline.refresh_playhead(previous_time)

    def _position_changed(self, position_ms: int) -> None:
        # The monotonic timeline clock drives playback so variable-frame-rate
        # media cannot make the playhead pause and jump between sparse frame
        # timestamps. Ignore position events while timeline playback is active,
        # and also ignore them when
        # the source is cleared (entering a still/gap), when a fresh source has
        # not yet been sought to its trim_start (_pending_seek_ms outstanding),
        # or when the player isn't actually playing. Otherwise the transient
        # reset QMediaPlayer emits around setSource/setPosition could snap the
        # playhead back to (start_time - trim_start) and loop the previous clip.
        if (
            self._timeline_playing
            or self._pending_seek_ms is not None
            or self.player.source().isEmpty()
            or self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState
        ):
            return
        clip = self.project.active_clip
        if not clip:
            return
        self.project.current_time = clip.timeline_time_at(position_ms / 1000)
        slide = self._slide_at_time(self.project.current_time)
        if slide is not None and not slide.overlay:
            self.player.pause()
            self._last_timeline_tick = time.monotonic()
        if self.project.current_time > clip.start_time + clip.display_duration:
            self.player.pause()
            self._last_timeline_tick = time.monotonic()
        self.timeline.refresh()
        self.video_view.update_annotations()

    def _tick_timeline_playback(self) -> None:
        if not self._timeline_playing:
            return
        now = time.monotonic()
        elapsed = now - self._last_timeline_tick
        self._last_timeline_tick = now

        # A clip's source is still loading toward its deferred seek: hold the
        # playhead here for the few ms until _media_status_changed seeks+plays,
        # so we don't advance past it or re-issue a play() that starts at 0.
        if self._pending_seek_ms is not None or getattr(self.video_view, "waiting_scrub_seek", False):
            self.audio_preview.sync(self.project, False)
            return

        previous_time = self.project.current_time
        previous_clip = self.project.active_clip_id
        previous_duration = self.project.duration
        self.project.prepare_playback()
        active = self._clip_at_time(previous_time)
        active_slide = self._slide_at_time(previous_time)
        on_image = active is not None and active.media_type == "image"

        player_was_playing_video = (
            self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
            and (active_slide is None or active_slide.overlay)
            and not on_image
        )

        self.project.duration = self._project_end_time()
        next_time = self.project.current_time + elapsed * self.project.playback_rate
        if next_time >= self.project.duration:
            self.project.current_time = self.project.duration
            self._timeline_playing = False
            self.timeline_clock.stop()
            self.player.pause()
            self.play_button.setText("▶")
        else:
            self.project.current_time = next_time
            next_active = self._clip_at_time(self.project.current_time)
            next_slide = self._slide_at_time(self.project.current_time)
            if (
                not player_was_playing_video
                or (next_slide is not None and not next_slide.overlay)
                or next_active is None
                or active is None
                or next_active.id != active.id
            ):
                self._sync_player_to_timeline(play=True)
            if self._timeline_playing and self._pending_seek_ms is None:
                self._maybe_cue_next_clip()
        self.audio_preview.sync(self.project, self._timeline_playing and self._pending_seek_ms is None)
        self._refresh_timeline_playhead(previous_time, previous_clip, previous_duration)
        self.video_view.update_annotations_for_time(previous_time, self.project.current_time)

    def _sync_player_to_timeline(self, *, play: bool, exact_seek: bool = False) -> None:
        # An explicit seek syncs narration once, after the video seek is set.
        if not exact_seek:
            self.audio_preview.sync(self.project, play and self._pending_seek_ms is None)
        slide = self._slide_at_time(self.project.current_time)
        clip = self._clip_at_time(self.project.current_time)
        if clip is None:
            self._pending_seek_ms = None
            self._pending_play = False
            # Nothing under the playhead (e.g. the clip there was deleted): stop
            # the player, drop its source, and clear the preview to black so the
            # deleted clip's last frame can't linger. A full-frame slide, if any,
            # still paints on top via the annotation layer.
            self.player.pause()
            if not self.player.source().isEmpty():
                self.player.setSource(QUrl())
            if getattr(self.video_view, "showing_scrub_frame", False):
                self.video_view.clear_scrub_frame()
            self.video_view.show_black()
            return
        if slide is not None and not slide.overlay:
            if getattr(self.video_view, "showing_scrub_frame", False):
                self.video_view.clear_scrub_frame()
            self.player.pause()
            self.video_view.update_annotations()
            return

        if self._media_check_pending(clip):
            self._pending_seek_ms = None
            self._pending_play = False
            self.player.pause()
            if not self.player.source().isEmpty():
                self.player.setSource(QUrl())
            self.video_view.show_black()
            return

        problem = self._cached_clip_media_problem(clip)
        if problem is not None:
            if getattr(self.video_view, "showing_scrub_frame", False):
                self.video_view.clear_scrub_frame()
            self.player.pause()
            self.player.setSource(QUrl())
            self.video_view.set_image(None)
            self.video_view.update_annotations()
            self.statusBar().showMessage(f"Cannot load {clip.name}: {problem}", 6000)
            return

        clip_changed = self.project.active_clip_id != clip.id
        if clip_changed:
            self.project.active_clip_id = clip.id

        if clip.media_type == "image":
            if getattr(self.video_view, "showing_scrub_frame", False):
                self.video_view.clear_scrub_frame()
            # Switch the view to the image; never feed it to QMediaPlayer.
            if clip_changed or not self.video_view.image_item.isVisible():
                self.player.stop()
                self.player.setSource(QUrl())
                self.video_view.set_image(clip.path)
            self.video_view.update_annotations()
            return

        source = QUrl.fromLocalFile(clip.path)
        target_ms = round(clip.source_time_at(self.project.current_time) * 1000)
        if play and not exact_seek and self._take_cue(clip, target_ms):
            return
        new_source = self.player.source() != source
        if new_source:
            if play and self.video_view.video_item.isVisible():
                self.video_view.begin_video_transition(target_ms)
            else:
                self.video_view.set_image(None)
            # setSource can emit the OLD source's LoadedMedia while stopping
            # it. Arm afterwards, then also handle an already-loaded new source.
            self._pending_seek_ms = None
            self._pending_play = False
            self.player.pause()
            self.player.setSource(source)
            self.player.setPlaybackRate(self.project.playback_rate * clip.effective_speed)
            self._pending_seek_ms = target_ms
            self._pending_play = play
            if getattr(self.video_view, "showing_scrub_frame", False):
                self.video_view.watch_scrub_seek()
            if not exact_seek:
                self.audio_preview.sync(self.project, False)
            self._media_status_changed(self.player.mediaStatus())
            return
        self.player.setPlaybackRate(self.project.playback_rate * clip.effective_speed)
        showing_scrub = getattr(self.video_view, "showing_scrub_frame", False)
        if not self.video_view.video_item.isVisible() and not showing_scrub:
            self.video_view.set_image(None)
        if self._pending_seek_ms is not None:
            self._pending_seek_ms = target_ms
            self._pending_play = play
            return
        self._pending_seek_ms = None
        # The tolerance avoids needless seeks at contiguous playback cuts.
        # User seeks, including frame stepping, must reach the exact position.
        if (showing_scrub
                or abs(self.player.position() - target_ms) > (0 if exact_seek else 80)):
            self._set_video_position(target_ms, use_current_frame=self.player.position() == target_ms)
        if play:
            self.player.play()

    def _media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if self._pending_seek_ms is None:
            return
        if status in (
            QMediaPlayer.MediaStatus.NoMedia,
            QMediaPlayer.MediaStatus.InvalidMedia,
        ):
            self._pending_seek_ms = None
            self._pending_play = False
            self.video_view.clear_video_transition()
            if getattr(self.video_view, "showing_scrub_frame", False):
                self.video_view.clear_scrub_frame()
                self._on_scrub_seek_failed()
            return
        if status not in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        ):
            return
        target_ms, play = self._pending_seek_ms, self._pending_play
        self._pending_seek_ms = None
        self._pending_play = False
        self.video_view.finish_transition_seek()
        self._set_video_position(target_ms)
        if play and self._timeline_playing:
            self.player.play()
        elif self.player.playbackState() == QMediaPlayer.PlaybackState.StoppedState:
            # A stopped Qt player remembers the seek but does not present a frame.
            self.player.pause()

    def _set_video_position(self, target_ms: int, *, use_current_frame: bool = False) -> None:
        if getattr(self.video_view, "showing_scrub_frame", False):
            # A stopped player records a new position without necessarily
            # presenting the decoded frame. Pause before the release seek.
            self.player.pause()
            requested_time = self.project.current_time
            target = self._scrub_target_at(requested_time)

            def allowed(source_time: float) -> bool:
                if target is None:
                    return False
                frame_time = target.timeline_time_at(source_time)
                actual = self._scrub_target_at(frame_time)
                if actual is None or target.clip_key != actual.clip_key:
                    return False
                return all(not ann.is_visible_at(frame_time) or ann.is_visible_at(requested_time)
                           for ann in self.project.annotations if ann.type == "redact")

            self.video_view.arm_scrub_seek(target_ms, use_current_frame=use_current_frame, allowed=allowed)
        self.player.setPosition(target_ms)

    # ── Cue player (instant cuts) ─────────────────────────────────────────

    # Start cueing this many seconds (wall clock) before a cut. Cueing a
    # 1080p clip with an 8 s keyframe interval took ~0.8 s when measured.
    CUE_LEAD_S = 3.0
    # How far the playhead may already be past the cued frame when the cut
    # is taken; beyond this, the normal seek path keeps the picture in sync.
    CUE_MAX_LATE_MS = 300
    _cue: _PlaybackCue | None = None

    def _next_cut_clip(self):
        """Return the video clip that starts at the next cut, if one is due
        to need a seek. Returns None when the next cut needs no cue."""
        now = self.project.current_time
        active = self._clip_at_time(now)
        if active is None or active.media_type == "image":
            return None
        cut = active.start_time + active.display_duration
        if (cut - now) / max(self.project.playback_rate, 0.01) > self.CUE_LEAD_S:
            return None
        nxt = self._clip_at_time(cut)
        if nxt is None or nxt.id == active.id or nxt.media_type == "image":
            return None
        slide = self._slide_at_time(cut)
        if slide is not None and not slide.overlay:
            return None
        if nxt.path == active.path and abs(nxt.trim_start - active.trim_end) * 1000 <= 80:
            return None  # contiguous footage: the playing player runs straight on
        if self._media_check_pending(nxt) or self._cached_clip_media_problem(nxt) is not None:
            return None
        return nxt

    def _maybe_cue_next_clip(self) -> None:
        nxt = self._next_cut_clip()
        if nxt is None:
            return
        target_ms = round(nxt.trim_start * 1000)
        cue = self._cue
        if cue is not None and (cue.clip_id, cue.path, cue.target_ms) == (nxt.id, nxt.path, target_ms):
            return
        player = self._cue_player
        source = QUrl.fromLocalFile(nxt.path)
        # As with the main player, setSource can report the old source's
        # status while stopping it, so arm the cue only afterwards.
        self._cue = None
        player.pause()
        if player.source() != source:
            player.setSource(source)
        self._cue = _PlaybackCue(nxt.id, nxt.path, target_ms)
        self._cue_status_changed(player.mediaStatus())

    def _cue_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        cue = self._cue
        if cue is None or cue.seek_issued:
            return
        if status in (QMediaPlayer.MediaStatus.NoMedia, QMediaPlayer.MediaStatus.InvalidMedia):
            self._cue = None
            return
        if status not in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
            QMediaPlayer.MediaStatus.EndOfMedia,
        ):
            return
        cue.seek_issued = True
        # Paused (not stopped) so the backend decodes and shows the target
        # frame now, on the hidden surface, rather than at play().
        self._cue_player.pause()
        self._cue_player.setPosition(cue.target_ms)

    def _cue_frame_arrived(self, frame) -> None:
        cue = self._cue
        if cue is None or not cue.seek_issued or cue.ready or not frame.isValid():
            return
        start = frame.startTime()
        if start >= 0:
            # Ignore frames from before the seek landed (or from the player's
            # previous clip): accept only a frame at or just after the cue.
            target_us = cue.target_ms * 1000
            if max(start, frame.endTime()) < target_us - 80_000 or start > target_us + 500_000:
                return
        cue.ready = True

    def _take_cue(self, clip: VideoClip, target_ms: int) -> bool:
        """At a cut, swap the cued player in instead of seeking. Returns
        False (leaving everything as it was) when no matching cue is ready."""
        cue = self._cue
        if (
            cue is None
            or not cue.ready
            or cue.clip_id != clip.id
            or cue.path != clip.path
            or cue.target_ms != round(clip.trim_start * 1000)
            or not -80 <= target_ms - cue.target_ms <= self.CUE_MAX_LATE_MS
            or self._cue_player.source() != QUrl.fromLocalFile(clip.path)
        ):
            return False
        old, new = self.player, self._cue_player
        old_audio, new_audio = self.audio, self._cue_audio
        old.pause()
        new_audio.setVolume(old_audio.volume())
        new_audio.setMuted(old_audio.isMuted())
        old_audio.setMuted(True)
        self.player, self._cue_player = new, old
        self.audio, self._cue_audio = new_audio, old_audio
        self._cue = None
        self._pending_seek_ms = None
        self._pending_play = False
        self.video_view.swap_video_items()
        if not self.video_view.video_item.isVisible():
            self.video_view.set_image(None)
        new.setPlaybackRate(self.project.playback_rate * clip.effective_speed)
        new.play()
        if new.duration() > 0:
            self._duration_changed(new.duration())
        return True

    def _clear_cue(self, *, release: bool = False) -> None:
        self._cue = None
        self._cue_player.pause()
        if release and not self._cue_player.source().isEmpty():
            self._cue_player.stop()
            self._cue_player.setSource(QUrl())

    def _duration_changed(self, duration_ms: int) -> None:
        clip = self.project.active_clip
        if not clip or clip.media_type != "video" or duration_ms <= 0 or self.store.is_read_only:
            return
        # Qt reports the container length, including trailing audio. A decoded
        # video probe is authoritative for cuts and must survive player reloads.
        cached = self._media_stat_cache.get((clip.media_type, clip.path))
        if cached and isinstance(self._media_problem_cache.get(cached[1]), VideoProbe):
            return
        if duration_ms == round(clip.duration * 1000):
            return
        old_span = clip.display_duration
        untrimmed = clip.trim_end <= 0 or (
            clip.source_out_limit is None and math.isclose(clip.trim_end, clip.duration, abs_tol=1e-6)
        )
        clip.duration = duration_ms / 1000
        if clip.source_in_limit is not None:
            clip.source_in_limit = min(clip.source_in_limit, clip.duration)
        if clip.source_out_limit is not None:
            clip.source_out_limit = min(clip.source_out_limit, clip.duration)
        clip.trim_start = max(clip.effective_source_in_limit, clip.trim_start)
        end = clip.effective_source_out_limit
        clip.trim_end = end if untrimmed else min(clip.trim_end, end)
        delta = clip.display_duration - old_span
        if delta:
            self.project.ripple_after(clip.start_time + old_span, delta, excluded_clip_id=clip.id)
        self._mark_dirty(history=False, review_relevant=bool(delta))

    # ── SAM / annotations ─────────────────────────────────────────────────

    def _add_sam_point(self, x: float, y: float) -> None:
        if not self.project.sam_points_enabled:
            self.sam_panel.set_status("Point placement is off. Enable it before adding SAM points.")
            return
        self.project.sam_points.append(SamPoint(x=x, y=y, type=self.project.sam_mode))
        self._mark_dirty()

    def _add_annotation(self, annotation: Annotation) -> None:
        self.project.annotations.append(annotation)
        self.project.selected_annotation_id = annotation.id
        self.project.active_panel = "labels"
        self._set_panel("labels")
        self._mark_dirty(review_relevant=True)

    def _delete_annotation(self, annotation_id: str) -> None:
        self.project.annotations = [
            ann for ann in self.project.annotations if ann.id != annotation_id
        ]
        if self.project.selected_annotation_id == annotation_id:
            self.project.selected_annotation_id = None
        self._mark_dirty(review_relevant=True)

    def _update_annotation_duration(self, annotation_id: str, duration: float) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is not None:
            ann.ann_duration = max(0.0, duration)
            self._mark_annotation_inspector_edit(duration_changed=ann)

    def _mark_annotation_inspector_edit(self, *, duration_changed: Annotation | None = None) -> None:
        # While a spinbox or slider gesture is open the edit is history-less
        # (review already reset when it began); the gesture's end pushes the
        # one undo snapshot. A direct call outside a gesture is a single step.
        if self.labels_panel.gesture.pending:
            # Reset review again if it was re-confirmed while this gesture was
            # still open (the same rule as the audio and slide panels).
            project = self.project
            reconfirmed = bool(
                project.phi_review_confirmed
                or project.deidentified_confirmed
                or project.audio_reviewed_for_phi
                or project.phi_review_progress
            )
            if reconfirmed:
                self._invalidate_review_attestations()
            self._autosave_snapshot = None
            self._record_dirty()
            self.video_view.update_annotations()
            if duration_changed is not None:
                self.labels_panel.refresh_selected_row(duration_changed)
                self.timeline.refresh()
            self._update_title()
        else:
            self._mark_dirty(review_relevant=True)

    def _find_annotation(self, annotation_id: str) -> Annotation | None:
        return next((a for a in self.project.annotations if a.id == annotation_id), None)

    def _update_annotation_label(self, annotation_id: str, text: str) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is not None:
            ann.label = text
            self._mark_dirty(review_relevant=True)

    def _update_annotation_color(self, annotation_id: str, color: str) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is not None:
            ann.color = color
            self._mark_dirty(review_relevant=True)

    def _set_annotation_visibility(self, annotation_id: str, visible: bool) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is not None:
            ann.visible = bool(visible)
            self._mark_dirty(review_relevant=True)

    def _update_annotation_font_size(self, annotation_id: str, size: int) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is not None:
            ann.font_size = max(8, int(size))
            self._mark_annotation_inspector_edit()

    def _update_annotation_stroke(self, annotation_id: str, width: int) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is not None:
            ann.geometry["width_px"] = float(max(1, int(width)))
            self._mark_annotation_inspector_edit()

    def _update_annotation_opacity(self, annotation_id: str, opacity: float) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is not None:
            ann.opacity = max(0.05, min(1.0, float(opacity)))
            self._mark_annotation_inspector_edit()

    def _update_annotation_show_label(self, annotation_id: str, show: bool) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is not None and ann.type in {"rect", "ellipse", "arrow"}:
            ann.show_label = bool(show)
            self._mark_dirty(review_relevant=True)

    def _delete_selected_annotation(self) -> None:
        ann_id = self.project.selected_annotation_id
        if ann_id:
            self.project.selected_annotation_id = None
            self._delete_annotation(ann_id)

    def _duplicate_annotation(self, annotation_id: str) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is None:
            return
        new_ann = copy.deepcopy(ann)
        new_ann.id = new_id()
        new_ann.frame_time = self.project.current_time
        self.project.annotations.append(new_ann)
        self.project.selected_annotation_id = new_ann.id
        self._mark_dirty(review_relevant=True)

    def _duplicate_selected_annotation(self) -> None:
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QTextEdit)):
            return
        ann_id = self.project.selected_annotation_id
        if ann_id:
            self._duplicate_annotation(ann_id)

    def _set_annotation_start_to_playhead(self, annotation_id: str) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is None:
            return
        ann.frame_time = self.project.current_time
        self._mark_dirty(review_relevant=True)

    def _set_annotation_end_to_playhead(self, annotation_id: str) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is None:
            return
        new_duration = self.project.current_time - ann.frame_time
        ann.ann_duration = max(0.1, new_duration)
        self._mark_dirty(review_relevant=True)

    def _on_view_selection_changed(self, ann_id) -> None:
        self.project.selected_annotation_id = ann_id if isinstance(ann_id, str) else None
        self.labels_panel.set_selected_annotation(self.project.selected_annotation_id)
        self._mark_dirty(history=False)
        self.video_view.update_annotations()

    def _on_panel_selection_changed(self, ann_id) -> None:
        new_id = ann_id if isinstance(ann_id, str) else None
        if new_id == self.project.selected_annotation_id:
            return
        self.project.selected_annotation_id = new_id
        self._mark_dirty(history=False)
        self.video_view.update_annotations()

    def _on_annotation_mutated(self) -> None:
        # Fires on every mouse-move of a canvas drag — keep it cheap. The canvas
        # repaints itself, and neither the Labels list nor the timeline renders
        # annotation geometry, so rebuilding them per move only made drags
        # stutter. The full refresh happens once on edit_committed.
        self._record_dirty()
        self._autosave_snapshot = None
        self._update_title()

    def _commit_canvas_edit(self) -> None:
        # A move/resize drag on the canvas just finished. The in-progress drag
        # only marked the project dirty; push a single undo snapshot now so the
        # whole gesture is one undoable step.
        self._mark_dirty(review_relevant=True)

    def _start_inline_label_edit(self, annotation_id: str) -> None:
        ann = self._find_annotation(annotation_id)
        if ann is None:
            return
        self.project.active_panel = "labels"
        self._mark_dirty(history=False)
        self.labels_panel.set_selected_annotation(annotation_id)
        self.labels_panel.label_edit.setFocus()
        self.labels_panel.label_edit.selectAll()

    def _cleanup_orphan_masks(self) -> None:
        """Delete mask PNGs no longer referenced by the saved/live project or any
        undo/redo snapshot. Runs only at close so deleting a mask annotation stays undoable
        for the whole session."""
        if getattr(self.store, "is_read_only", False):
            return
        if getattr(self, "_preserved_unreadable", None) is not None:
            return  # a preserved unreadable autosave may still reference these assets
        if any(self.store.project_path.parent.glob("project.unreadable-*.json")):
            return  # ...including one preserved by an earlier session
        masks_dir = self.store.project_path.parent / "masks"
        history_snapshots = [
            json.loads(snapshot) for snapshot in (*self._undo_stack, *self._redo_stack)
        ]
        snapshots = [self.project.to_dict(), *history_snapshots]
        if self.store.project_path.exists():
            # A clean New project can share the prior autosave folder without
            # replacing its project.json. Keep that saved document recoverable.
            saved = ProjectStore.read_data(self.store.project_path)
            if manifest_schema_version(saved) > SCHEMA_VERSION:
                return
            rebase_managed_assets(saved, self.store.project_path.parent)
            snapshots.append(saved)
        masks = referenced_mask_paths(snapshots)
        root = masks_dir.resolve()
        if all(Path(path).is_relative_to(root) and Path(path).is_file() for path in masks):
            delete_orphan_masks(masks_dir, masks)
        media_dir = self.store.project_path.parent / MEDIA_DIR_NAME
        if media_dir.is_dir():
            # MPG working copies no document, undo step, or saved file still
            # uses. Only files the app named are candidates: the folder may hold
            # the user's own footage. Copies are matched by name, which is unique
            # to the source, so a moved project folder keeps its copies.
            canonical = media_dir.parent.resolve() / media_dir.name
            used_names = {Path(path).name for path in referenced_clip_paths(snapshots)}
            delete_orphan_masks(
                media_dir,
                {str(canonical / name) for name in used_names},
                only=lambda name: is_working_copy_name(name)
                or is_stale_conversion_file(media_dir / name),
            )

    def _shutdown_threads(self) -> bool:
        """Stop background workers so Qt does not abort with 'QThread: Destroyed
        while thread is still running' when the window closes mid-export or
        mid-SAM-run. Cooperative workers (export, SAM propagation) stop promptly;
        a worker stuck in an uninterruptible torch/ffmpeg C call is force-terminated
        after a grace period. Returns True if any thread had to be force-terminated
        (heap may be inconsistent — the caller should exit immediately)."""
        shutdown_audio = getattr(self.audio_panel, "shutdown_audio_import", None)
        if shutdown_audio is not None:
            shutdown_audio()
        pairs = [
            ("_export_thread", "_export_worker"),
            ("_import_thread", "_import_worker"),
            ("_sam_probe_thread", "_sam_probe_worker"),
            ("_sam_download_thread", "_sam_download_worker"),
            ("_sam_segment_thread", "_sam_segment_worker"),
            ("_sam_propagation_thread", "_sam_propagation_worker"),
        ]
        force_terminated = False
        for thread_attr, worker_attr in pairs:
            worker = getattr(self, worker_attr, None)
            if worker is not None:
                try:
                    worker.cancel()
                except Exception:  # noqa: BLE001
                    pass
            thread = getattr(self, thread_attr, None)
            if thread is None:
                continue
            try:
                if thread.isRunning():
                    thread.quit()
                    if not thread.wait(5000):
                        # A blocking torch/ffmpeg call can't be interrupted
                        # cooperatively; force it down so the process can exit.
                        thread.terminate()
                        thread.wait(2000)
                        force_terminated = True
            except RuntimeError:
                # Underlying C++ thread object already deleted (deleteLater fired).
                pass
        return force_terminated

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._save_in_progress:
            self.statusBar().showMessage("Wait for the save to finish, or cancel it, before closing.", 6000)
            event.ignore()
            return
        self._flush_pending_edits()
        updater = getattr(self, "_update_workflow", None)
        if updater is not None and not updater.can_close():
            event.ignore()
            return
        if self.audio_panel.recording_pending:
            self.audio_panel.status.setText("Stop recording and wait for it to finish before closing.")
            self.statusBar().showMessage("Stop recording and wait for it to finish before closing.", 6000)
            event.ignore()
            return
        if self._has_active_background_job():
            reply = QMessageBox.question(
                self,
                "Work in progress",
                "An export or SAM job is still running. Closing now will cancel it "
                "and its result will be lost. Close anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        # Save BEFORE touching threads, while the heap is known-good — if a worker
        # later has to be force-terminated mid-allocation, the project is already
        # safely on disk. Never close silently after a failed dirty save.
        self._finish_pending_autosave(wait=True)
        if not getattr(self.store, "is_read_only", False) and (
            self.dirty or (updater is not None and updater.install_pending
                           and self._has_case_content(self.project)
                           and not self.store.project_path.is_file())
        ):
            blocked_path = getattr(self, "_autosave_blocked_path", None)
            if blocked_path is not None and self.store.project_path == blocked_path:
                QMessageBox.warning(
                    self, "Save As required",
                    "The unreadable autosave could not be moved aside. Use Save As "
                    "to keep your new work before closing; the original file will be preserved.",
                )
                event.ignore()
                return
            try:
                self.store.save(self.project)
                self.dirty = False
                self._autosave_snapshot = None
            except Exception as exc:  # noqa: BLE001
                QMessageBox.critical(self, "Save failed", str(exc))
                event.ignore()
                return
        if updater is not None and not updater.before_window_close():
            event.ignore()
            return
        self._closing = True
        self._autosave_writer.shutdown()
        self._cancel_restored_media_check()
        self._cancel_scrub_preview()
        self.audio_preview.stop()
        for timer_attr in ("autosave_timer", "_sam_heartbeat_timer",
                           "_startup_sam_timer", "_startup_tutorial_timer"):
            timer = getattr(self, timer_attr, None)
            if timer is not None:
                timer.stop()
        force_terminated = self._shutdown_threads()
        if force_terminated:
            # A thread was killed at an arbitrary instruction (possibly inside the
            # torch/Metal or ffmpeg allocator). Skip graceful Qt teardown, which
            # could deadlock or segfault on the corrupted state, and exit now.
            os._exit(0)
        # Workers are stopped, so no new mask files can appear mid-scan.
        try:
            self._cleanup_orphan_masks()
        except Exception:  # noqa: BLE001
            pass
        super().closeEvent(event)
