import subprocess
from threading import Event, get_ident
from time import monotonic

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QScrollArea

from neuroedit_desktop.models import Annotation, ProjectState, VideoClip
from neuroedit_desktop.ui import timeline_thumbnails
from neuroedit_desktop.ui.editor_panels import TimelineCanvas


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_filmstrip_uses_trimmed_source_times_in_the_visible_viewport(app):
    canvas = TimelineCanvas(ProjectState())
    band = canvas._filmstrip_band()
    view = QRect(canvas.LABEL_W + 10_000, band.top(), 320, band.height())
    videos = (("/tmp/long.mp4", 0, 100, 1900, 2.0), ("/tmp/offscreen.mp4", 2200, 0, 10, 1.0))
    for zoom in (20.0, 80.0):
        tiles = canvas._layout_filmstrip(view, zoom, videos, (), ())
        assert 1 <= len(tiles) <= 10
        for (path, source_ms), tile in tiles:
            assert path == "/tmp/long.mp4"
            assert tile.intersects(view)
            expected_ms = 100_000 + (tile.center().x() + 0.5 - canvas.LABEL_W) / zoom * 2000
            assert expected_ms - 1 <= source_ms <= expected_ms
        covers = ((0.0, 2000.0),)
        assert canvas._layout_filmstrip(view, zoom, videos, (), covers) == []


def test_two_hour_timeline_caches_viewport_and_updates_redactions(app, monkeypatch):
    project = ProjectState(zoom=80.0, clips=[
        VideoClip(str(i), "/tmp/case.mp4", f"Cut {i}", duration=7200,
                  start_time=10 * i, trim_start=10 * i, trim_end=10 * (i + 1))
        for i in range(720)
    ])
    canvas = TimelineCanvas(project)
    monkeypatch.setattr(canvas._thumbnails, "show", lambda _keys: None)
    scroll = QScrollArea()
    scroll.resize(800, 320)
    scroll.setWidget(canvas)
    scroll.show()
    try:
        app.processEvents()
        scroll.horizontalScrollBar().setValue(3600 * 80)
        app.processEvents()
        cache = canvas._static_cache
        assert cache is not None
        assert cache.width() <= scroll.width() * cache.devicePixelRatio()
        assert canvas._filmstrip_tiles
        assert canvas._filmstrip_tiles[0][0][1] > 3_500_000
        project.current_time = 3601
        canvas.repaint(QRect(3601 * 80 + canvas.LABEL_W, 0, 16, canvas.height()))
        assert canvas._static_cache is cache
        # A relink changes no geometry, but must replace the source images.
        project.clips[360].path = "/tmp/relinked.mp4"
        canvas.repaint()
        assert any(key[0] == "/tmp/relinked.mp4" for key, _ in canvas._filmstrip_tiles)
        project.clips[360].path = "/tmp/case.mp4"
        canvas.repaint()
        # Adding a redaction to any split must invalidate linked thumbnails.
        project.annotations.append(Annotation("redact", 1, 1, "redact", "", "#000"))
        canvas.repaint()
        assert canvas._filmstrip_tiles == []
    finally:
        scroll.close()


def test_redaction_drops_raw_linked_clip_thumbnails_even_after_caching(app, monkeypatch):
    main_thread = get_ident()
    decode_threads = []

    def decode(path, times, _stop):
        decode_threads.append(get_ident())
        image = QImage(96, 54, QImage.Format.Format_RGB32)
        image.fill(QColor("#fa1251"))
        return {ms: image for ms in times}

    monkeypatch.setattr(timeline_thumbnails, "_decode_thumbnails", decode)
    clips = [
        VideoClip(id="a", path="/tmp/same.mp4", name="First", trim_end=2),
        VideoClip(id="b", path="/tmp/same.mp4", name="Second", start_time=2, trim_start=2, trim_end=4),
    ]
    project = ProjectState(clips=clips, zoom=80.0)
    canvas = TimelineCanvas(project)
    scroll = QScrollArea()
    scroll.resize(500, 280)
    scroll.setWidget(canvas)
    scroll.show()
    try:
        deadline = monotonic() + 5
        point = (canvas.LABEL_W + 25, canvas._filmstrip_band().center().y())
        while canvas.grab().toImage().pixelColor(*point) != QColor("#fa1251"):
            assert monotonic() < deadline, "The background decoder did not paint a thumbnail"
            QTest.qWait(25)
        assert decode_threads and all(thread != main_thread for thread in decode_threads)
        assert canvas._static_cache is not None
        cache_key = canvas._static_cache.cacheKey()
        canvas._refresh_filmstrip()
        QTest.qWait(10)
        assert canvas._static_cache.cacheKey() == cache_key

        # A redaction in the first clip hides the same source in the second.
        project.annotations.append(Annotation(
            id="redact", frame_time=0.5, ann_duration=0.5, type="redact", label="", color="#000000",
        ))
        canvas.set_project(project)
        image = canvas.grab().toImage()
        assert image.pixelColor(*point) != QColor("#fa1251")
        assert canvas._filmstrip_tiles == []
    finally:
        scroll.close()


def test_open_timeline_populates_visible_sources_before_filling_their_strips(app, monkeypatch):
    batches = []

    def decode(path, times, _stop):
        batches.append((path, times))
        image = QImage(96, 54, QImage.Format.Format_RGB32)
        image.fill(QColor("blue"))
        return {ms: image for ms in times}

    monkeypatch.setattr(timeline_thumbnails, "_decode_thumbnails", decode)
    clips = [
        VideoClip(id=str(i), path=f"/tmp/clip-{i}.mp4", name=f"Clip {i}",
                  start_time=4 * i, trim_start=0, trim_end=4)
        for i in range(4)
    ]
    canvas = TimelineCanvas(ProjectState(clips=clips, zoom=100.0))
    scroll = QScrollArea()
    scroll.resize(875, 310)
    scroll.setWidget(canvas)
    scroll.show()
    try:
        deadline = monotonic() + 5
        while not canvas._filmstrip_tiles or any(
                canvas._thumbnails.image(key) is None for key, _ in canvas._filmstrip_tiles):
            assert monotonic() < deadline, "Visible filmstrip did not finish loading"
            QTest.qWait(20)
        assert len(canvas._filmstrip_tiles) > 6
        assert batches[0][0] == clips[0].path and len(batches[0][1]) == 1
        assert batches[1][0] == clips[1].path and len(batches[1][1]) == 1
        assert {path for path, _ in batches} == {clips[0].path, clips[1].path}
    finally:
        scroll.close()


def test_decoder_returns_small_stills_at_the_requested_source_times(tmp_path):
    from neuroedit_desktop.exporter import resolve_ffmpeg

    ffmpeg = resolve_ffmpeg()
    if not ffmpeg:
        pytest.skip("The real thumbnail decoder test requires FFmpeg")
    path = tmp_path / "colors.mp4"
    subprocess.run([
        ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=red:s=200x120:d=1:r=15",
        "-f", "lavfi", "-i", "color=blue:s=200x120:d=1:r=15",
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264",
        "-pix_fmt", "yuv420p", str(path),
    ], check=True, timeout=30)
    images = timeline_thumbnails._decode_thumbnails(str(path), [500, 1500], Event())
    assert set(images) == {500, 1500}
    red, blue = images[500].pixelColor(25, 20), images[1500].pixelColor(25, 20)
    assert red.red() > 180 and red.blue() < 40
    assert blue.blue() > 180 and blue.red() < 40
    assert all(image.width() <= 96 and image.height() <= 54 for image in images.values())


def test_hiding_the_timeline_stops_its_active_thumbnail_batch(app, monkeypatch):
    started = Event()
    finished = Event()

    def decode(_path, _times, stop):
        started.set()
        if stop.wait(2):
            finished.set()
        return {}

    monkeypatch.setattr(timeline_thumbnails, "_decode_thumbnails", decode)
    canvas = TimelineCanvas(ProjectState(clips=[
        VideoClip(id="a", path="/tmp/source.mp4", name="Clip", trim_end=8),
    ], zoom=80.0))
    canvas.show()
    try:
        deadline = monotonic() + 5
        while not started.is_set():
            assert monotonic() < deadline, "The background decoder did not start"
            QTest.qWait(20)
        canvas.hide()
        assert finished.wait(1)
    finally:
        canvas.close()
