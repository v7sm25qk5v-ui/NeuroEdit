"""Work skipped for speed must still happen as soon as something it shows changes."""
from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget

from neuroedit_desktop import exporter
from neuroedit_desktop.models import Annotation, AudioTrack, ProjectState, Slide, VideoClip
from neuroedit_desktop.ui import editor_panels, timeline_thumbnails
from neuroedit_desktop.ui import styles as ui_styles
from neuroedit_desktop.ui.canvas import AnnotationGraphicsItem
from neuroedit_desktop.ui.editor_panels import SlidePreview, TimelineCanvas
from neuroedit_desktop.ui.timeline_thumbnails import TimelineThumbnails
from test_main_window_headless import app, window  # noqa: F401


def _picture(path, size=64, color="#cc0000"):
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return str(path)


def _case():
    return ProjectState(
        clips=[VideoClip("a", "/tmp/a.mp4", "A", duration=4, trim_end=4),
               VideoClip("b", "/tmp/b.mp4", "B", duration=4, start_time=4, trim_end=4)],
        annotations=[Annotation("one", 1, 1, "text", "One", "#ffffff"),
                     Annotation("two", 5, 1, "text", "Two", "#ffffff")],
    )


def test_timeline_is_redrawn_only_when_something_on_it_changed(app):  # noqa: F811
    project = _case()
    project.audio_tracks.append(AudioTrack("t", "/tmp/one.wav", "Voice", duration=2))
    canvas = TimelineCanvas(project)
    canvas.resize(800, 320)
    canvas.show()
    try:
        canvas.set_project(project)  # Settle the canvas size first.
        canvas.grab()
        drawn = canvas._static_cache
        canvas.set_project(project)
        canvas.grab()
        assert drawn is not None and canvas._static_cache is drawn

        def rename():
            project.clips[0].name = "Renamed"

        def relink_audio():
            project.audio_tracks[0].path = "/tmp/two.wav"

        def recolor():
            project.annotations[0].color = "#00ff00"

        for change in (rename, relink_audio, recolor):
            change()
            canvas.set_project(project)
            canvas.grab()
            assert canvas._static_cache is not drawn, change.__name__
            drawn = canvas._static_cache

        canvas.set_project(ProjectState.from_dict(project.to_dict()))
        canvas.grab()
        assert canvas._static_cache is not drawn  # Undo and opening replace the project.
    finally:
        canvas.close()


def test_lists_keep_their_rows_until_a_row_changes(window):  # noqa: F811
    window.project.clips[:] = _case().clips
    window.project.annotations[:] = _case().annotations
    window.refresh()
    labels, clips = window.labels_panel, window.media_panel
    labels.refresh()
    clips.refresh()
    label_row, clip_row = labels.list_widget.item(0), clips.clip_list.item(0)

    window.project.selected_annotation_id = "two"
    window.project.active_clip_id = "b"
    labels.refresh()
    clips.refresh()
    assert labels.list_widget.item(0) is label_row and clips.clip_list.item(0) is clip_row
    assert labels._selected_id() == "two"
    assert clips.clip_list.currentRow() == 1

    window.project.annotations[1].label = "Changed"
    labels.refresh_selected_row(window.project.annotations[1])
    window.project.annotations[1].label = "Two"
    labels.refresh()
    assert "Two" in labels.list_widget.item(1).text()

    del window.project.annotations[0]
    window.project.clips[1].name = "Renamed"
    labels.refresh()
    clips.refresh()
    assert labels.list_widget.count() == 1 and labels._selected_id() == "two"
    assert clips.clip_list.item(1).text().startswith("Renamed")


def test_theme_switch_restores_what_it_paused(window, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ui_styles, "apply_app_style", lambda *_a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        window._apply_theme_mode("dark")
    assert not any(widget.uniformItemSizes() for widget in window.findChildren(QListWidget))
    # The input filter still commits a panel's pending edit on input elsewhere.
    committed = []
    window.labels_panel.gesture.commit = lambda: committed.append(True)
    QTest.keyClick(window.timeline, Qt.Key.Key_Shift)
    assert committed


def test_slide_preview_decodes_each_picture_once(app, tmp_path, monkeypatch):  # noqa: F811
    opened = []

    def pixmap(path):
        opened.append(path)
        return QPixmap(path)

    monkeypatch.setattr(editor_panels, "QPixmap", pixmap)
    red, blue = _picture(tmp_path / "red.png"), _picture(tmp_path / "blue.png", color="#0000cc")
    preview = SlidePreview()
    preview.resize(200, 120)
    shown = []
    for path in (red, red, blue):
        preview.set_slide(Slide("s", "", image_path=path))
        shown.append(preview.grab().toImage().pixelColor(100, 60).name())
    assert opened == [red, blue]
    assert shown == ["#cc0000", "#cc0000", "#0000cc"]

    def center():
        return preview.grab().toImage().pixelColor(100, 60).name()

    _picture(tmp_path / "blue.png", size=80, color="#00cc00")  # Edited in another program.
    assert center() == "#00cc00"
    (tmp_path / "blue.png").unlink()
    assert center() == "#000000"


def test_pixmap_cache_drops_the_oldest_first_and_ignores_missing_files(app):  # noqa: F811
    item = AnnotationGraphicsItem.__new__(AnnotationGraphicsItem)
    item._PIXMAP_CACHE_BYTES = 3 * 64 * 64 * 4
    cache = {}
    for name in "abcd":
        pix = QPixmap(64, 64)
        item._make_room(cache, pix)
        cache[name] = pix
    assert list(cache) == ["b", "c", "d"]
    item._make_room(cache, QPixmap("/nonexistent/mask.png"))
    assert list(cache) == ["b", "c", "d"]
    item._make_room(cache, QPixmap(512, 512))  # Bigger than the whole budget.
    assert cache == {}


def test_export_keeps_an_oversized_picture_beside_the_small_ones(app, monkeypatch):  # noqa: F811
    exp = exporter.ProjectExporter.__new__(exporter.ProjectExporter)
    monkeypatch.setattr(exporter.ProjectExporter, "_IMAGE_CACHE_BYTES", 2 * 64 * 64 * 4)
    small = [QImage(64, 64, QImage.Format.Format_ARGB32) for _ in range(3)]
    photo, other_photo = (QImage(512, 512, QImage.Format.Format_ARGB32) for _ in range(2))
    cache = {}
    exp._remember_image(cache, "photo", photo)
    for i, image in enumerate(small):
        exp._remember_image(cache, f"mask{i}", image)
    # The photo stays beside the masks, which keep to their own budget.
    assert set(cache) == {"photo", "mask1", "mask2"}
    exp._remember_image(cache, "other", other_photo)
    assert set(cache) == {"other", "mask1", "mask2"}


def test_expired_thumbnail_stays_until_its_replacement_is_ready(app, monkeypatch):  # noqa: F811
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(timeline_thumbnails, "monotonic", lambda: clock.now)
    thumbnails = TimelineThumbnails(QApplication.instance())
    old, key = QImage(8, 8, QImage.Format.Format_RGB32), ("/tmp/a.mp4", 0)
    thumbnails._cache[key] = (101.0, old)
    clock.now = 200.0
    assert thumbnails.image(key) is old
    assert thumbnails._timer.isActive()  # and a fresh one has been asked for
    thumbnails.clear()
    assert thumbnails.image(key) is None


def test_expired_thumbnail_is_cleared_when_its_file_is_gone(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(timeline_thumbnails, "_decode_batch", lambda *_args: {})
    thumbnails = TimelineThumbnails(QApplication.instance())
    key = ("/tmp/gone.mp4", 0)
    thumbnails._cache[key] = (0.0, QImage(8, 8, QImage.Format.Format_RGB32))
    repaints = []
    thumbnails.changed.connect(lambda: repaints.append(thumbnails.image(key)))
    thumbnails.show([key])
    for _ in range(100):
        if repaints:
            break
        QTest.qWait(10)
    thumbnails.pause()
    assert repaints == [None]


@pytest.mark.skipif(sys.platform != "darwin", reason="Only macOS loads OpenCV ahead of its import")
def test_opencv_is_loaded_before_its_import():
    code = """
import ctypes, sys
from neuroedit_desktop.video_probe import preload_cv2
dyld = ctypes.CDLL(None)
dyld._dyld_get_image_name.restype = ctypes.c_char_p
def loaded():
    return any(b"/cv2/cv2" in dyld._dyld_get_image_name(i) for i in range(dyld._dyld_image_count()))
assert not loaded()
preload_cv2()
assert loaded() and "cv2" not in sys.modules
import cv2
assert cv2.VideoCapture
"""
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)
