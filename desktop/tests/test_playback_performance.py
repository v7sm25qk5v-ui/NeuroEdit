"""Playback and overlay lookups should agree at cuts, including during live edits."""
from __future__ import annotations

from statistics import median
from time import perf_counter_ns
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtMultimedia import QMediaPlayer

from neuroedit_desktop.models import Annotation, ProjectState, Slide, VideoClip
from neuroedit_desktop.ui import main_window
from test_undo_history import _StubLabel, _StubPlayer, _annotation_item, _window


def _cut():
    return ProjectState(clips=[
        VideoClip("a", "a.mp4", "A", start_time=0, trim_end=4, speed=2, fade_out=1),
        VideoClip("b", "b.mp4", "B", start_time=2, trim_end=2, fade_in=1, fade_color="#ffffff"),
    ])


def test_preview_fade_uses_incoming_clip_at_cut():
    project = _cut()
    project.current_time = 2
    item = _annotation_item(project)
    frame = QImage(16, 16, QImage.Format.Format_RGB32)
    frame.fill(QColor("red"))
    with QPainter(frame) as painter:
        item._paint_fade_overlay(painter, 16, 16)
    assert frame.pixelColor(8, 8) == QColor("white")
    assert item.time_state(1.75) != item.time_state(2.25)


def test_playback_lookup_follows_retiming_and_undo():
    project = _cut()
    window = _window(project)
    original = window._undo_stack[-1]
    project.prepare_playback()
    assert window._clip_at_time(2) is project.clips[1]
    assert project.set_clip_speed(project.clips[0], 1)
    assert window._clip_at_time(2) is project.clips[0]
    assert window._clip_at_time(4) is project.clips[1]
    window._load_active_clip = lambda: None
    window._apply_snapshot(original)
    assert window._clip_at_time(2) is window.project.clips[1]


@pytest.mark.parametrize("starts", [[0, 2], [0, 3], [0, 0], [2, 0], [0, 1]])
def test_indexed_lookup_preserves_boundaries_gaps_and_original_clip_order(starts):
    project = _cut()
    for clip, start in zip(project.clips, starts):
        clip.start_time = start
    before = project.to_dict()
    positions = [-1, 0, 1, 1.999999, 2, 2.5, 3, 3.999999, 4, 5]
    expected = [project.clip_at_time(t) for t in positions]
    project.prepare_playback()
    assert project.to_dict() == before
    for t, clip in zip(positions, expected):
        assert project.clip_at_time(t) is clip


def test_reordering_with_overlap_invalidates_playback():
    project = _cut()
    window = _window(project)
    project.prepare_playback()
    project.clips[1].start_time = 1
    window._invalidate_project_end_time()
    project.prepare_playback()
    assert window._clip_at_time(1.5) is project.clips[0]


def test_two_hour_playback_avoids_clip_scans(monkeypatch):
    """Run with pytest -s for tick timings excluding decoding and painting."""
    class Clips(list):
        scans = 0

        def __iter__(self):
            self.scans += 1
            return super().__iter__()

    clips = Clips(
        VideoClip(str(i), "recording.mp4", "Cut", duration=7200, start_time=i * 10,
                  trim_start=i * 10, trim_end=i * 10 + 10)
        for i in range(720)
    )
    project = ProjectState(
        clips=clips,
        slides=[Slide(str(i), "Title", start_time=i * 180, duration=3, overlay=True) for i in range(40)],
        annotations=[Annotation(str(i), i * 6, 3, "arrow", "Landmark", "#44ffaa") for i in range(1200)],
    )
    window = _window(project)
    window._timeline_playing = True
    window.time_label = _StubLabel()
    window.player = _StubPlayer(QMediaPlayer.PlaybackState.PlayingState)
    overlay = _annotation_item(project)
    window.video_view.update_annotations_for_time = lambda a, b: overlay.time_state(a) != overlay.time_state(b)
    window._project_end_time()
    monkeypatch.setattr(main_window, "time", SimpleNamespace(monotonic=lambda: 1 / 30))
    for offset in (1, 8):  # Steady playback and within the next cut's cue window.
        samples = []
        for i in range(300):
            cut = 648 + i // 100
            project.current_time = cut * 10 + offset + (i % 50) / 30
            project.active_clip_id = clips[cut].id
            window._last_timeline_tick = 0
            start = perf_counter_ns()
            window._tick_timeline_playback()
            samples.append((perf_counter_ns() - start) / 1e6)
            if i == 0:
                clips.scans = 0
        print(f"Clip offset {offset}s, median {median(samples):.3f} ms")
        assert clips.scans == 0
