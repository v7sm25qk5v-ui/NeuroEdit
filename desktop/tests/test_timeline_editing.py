from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QContextMenuEvent, QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from neuroedit_desktop.models import (  # noqa: E402
    Annotation,
    AudioTrack,
    ProjectState,
    Slide,
    TimelineMarker,
    TranscriptSegment,
    VideoClip,
)
from neuroedit_desktop.ui import editor_panels  # noqa: E402
from neuroedit_desktop.ui.editor_panels import (  # noqa: E402
    RichTimelineWidget,
    TimelineCanvas,
    TrashDropTarget,
    project_end_time,
)


@pytest.fixture(scope="module", autouse=True)
def app() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("delta, expected_start", [(-2.0, 8.0), (2.0, 12.0), (-20.0, 0.0)])
def test_ripple_keeps_mask_samples_and_captions_with_their_owner(delta, expected_start):
    project = ProjectState(
        audio_tracks=[
            AudioTrack(id="later", path="voice.wav", name="Later", start_time=10, duration=2),
            AudioTrack(id="early", path="other.wav", name="Earlier", start_time=0, duration=20),
        ],
        transcript_segments=[
            TranscriptSegment("linked", "later", 10, 11, "Linked caption"),
            TranscriptSegment("unlinked", None, 10, 11, "Independent caption"),
            TranscriptSegment("unmoved", "early", 10, 11, "Unmoved narration"),
        ],
        annotations=[Annotation(
            id="tracked", frame_time=10, ann_duration=2, type="tracked-mask",
            label="Tracked", color="#fff", mask_frames=[
                {"time": 10, "mask_path": "first.png"},
                {"time": 11, "mask_path": "second.png"},
            ],
        )],
    )

    project.ripple_after(5, delta)

    assert project.audio_tracks[0].start_time == expected_start
    for segment in project.transcript_segments[:2]:
        assert segment.start_time == expected_start
        assert segment.end_time == expected_start + 1
    assert project.transcript_segments[2].start_time == 10
    annotation = project.annotations[0]
    assert annotation.frame_time == expected_start
    assert annotation.mask_path_at(expected_start + 1) == "second.png"
    assert [frame["time"] for frame in annotation.mask_frames] == [expected_start, expected_start + 1]


def _clip(clip_id: str = "clip-1", start: float = 0.0, duration: float = 10.0) -> VideoClip:
    return VideoClip(
        id=clip_id,
        path="/tmp/example.mp4",
        name="Example",
        duration=duration,
        start_time=start,
        trim_start=0.0,
        trim_end=duration,
    )


def _marker(marker_id: str = "marker-1", at: float = 2.0, label: str = "Key moment") -> TimelineMarker:
    return TimelineMarker(id=marker_id, time=at, label=label)


def _project(**kwargs) -> ProjectState:
    project = ProjectState()
    project.zoom = 100.0
    for key, value in kwargs.items():
        setattr(project, key, value)
    return project


def _press(canvas: TimelineCanvas, x: float, y: float) -> None:
    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(x, y),
        QPointF(x, y),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.mousePressEvent(event)


def _release(canvas: TimelineCanvas, x: float, y: float) -> None:
    event = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        QPointF(x, y),
        QPointF(x, y),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.mouseReleaseEvent(event)


# --- _snap_time -------------------------------------------------------------


def test_snap_time_snaps_to_playhead_within_threshold() -> None:
    project = _project(current_time=5.0)
    canvas = TimelineCanvas(project)
    # zoom 100 px/s -> threshold 10 px = 0.1 s
    assert canvas._snap_time(5.05, "clip", "other") == 5.0


def test_snap_time_does_not_snap_outside_threshold() -> None:
    project = _project(current_time=5.0)
    canvas = TimelineCanvas(project)
    assert canvas._snap_time(5.2, "clip", "other") == 5.2


def test_snap_time_excludes_dragged_item() -> None:
    project = _project(current_time=50.0)
    project.clips.extend([
        _clip("preceding", start=0.0, duration=3.0),
        _clip("clip-1", start=3.0),
    ])
    canvas = TimelineCanvas(project)
    # Another item snaps to clip-1's unique end edge...
    assert canvas._snap_time(12.95, "clip", "other") == 13.0
    # ...but clip-1 itself does not snap to its own edge.
    assert canvas._snap_time(12.95, "clip", "clip-1") == 12.95


def test_snap_time_respects_toggle_off() -> None:
    project = _project(current_time=5.0)
    canvas = TimelineCanvas(project)
    canvas.snap_enabled = False
    assert canvas._snap_time(5.05, "clip", "other") == 5.05


def test_snap_time_threshold_scales_with_zoom() -> None:
    project = _project(current_time=5.0)
    project.zoom = 10.0  # threshold 10 px = 1.0 s
    canvas = TimelineCanvas(project)
    assert canvas._snap_time(5.8, "clip", "other") == 5.0


# --- Zoom-to-fit ------------------------------------------------------------


def test_zoom_to_fit_and_toggle_back() -> None:
    project = _project()
    project.clips.append(_clip(duration=500.0))
    widget = RichTimelineWidget(project)
    widget.resize(1200, 400)
    widget.show()
    QApplication.processEvents()
    prior_zoom = project.zoom

    widget._zoom_to_fit()

    viewport_width = widget.scroll.viewport().width()
    assert project.zoom * project_end_time(project) <= viewport_width - TimelineCanvas.LABEL_W
    assert 2.0 <= project.zoom <= 300.0
    assert project.zoom < prior_zoom
    assert widget.scroll.horizontalScrollBar().value() == 0

    widget._zoom_to_fit()  # toggle back
    assert project.zoom == prior_zoom
    widget.hide()


def test_project_end_time_ignores_zero_duration_audio_placeholders() -> None:
    project = _project()
    project.clips.append(_clip(duration=5.0))
    project.audio_tracks.append(
        AudioTrack(
            id="empty",
            path="/tmp/empty.m4a",
            name="Empty",
            start_time=40.0,
            duration=0.0,
        )
    )

    assert project_end_time(project) == pytest.approx(5.0)


def test_project_end_time_is_not_extended_by_markers() -> None:
    project = _project()
    project.clips.append(_clip(duration=5.0))
    project.markers.append(_marker(at=5.0))

    assert project_end_time(project) == pytest.approx(5.0)


def test_trim_end_ripples_later_clips_and_updates_total() -> None:
    project = _project()
    first = _clip("first", start=0.0, duration=5.0)
    second = _clip("second", start=5.0, duration=5.0)
    project.clips.extend([first, second])
    canvas = TimelineCanvas(project)

    canvas._apply_trim_end(first, 3.0)

    assert first.display_duration == pytest.approx(3.0)
    assert second.start_time == pytest.approx(3.0)
    assert project_end_time(project) == pytest.approx(8.0)


def test_trim_ripple_shifts_downstream_timeline_items() -> None:
    project = _project()
    first = _clip("first", start=0.0, duration=5.0)
    second = _clip("second", start=5.0, duration=5.0)
    project.clips.extend([first, second])
    project.slides.append(Slide(id="slide", title="Still", start_time=5.0))
    project.audio_tracks.append(
        AudioTrack(id="audio", path="/tmp/a.m4a", name="Audio", start_time=5.0, duration=2.0)
    )
    project.markers.append(_marker(at=5.0))
    project.annotations.append(
        Annotation(
            id="ann", frame_time=5.0, ann_duration=1.0, type="arrow",
            label="Target", color="#fff",
        )
    )
    canvas = TimelineCanvas(project)

    canvas._apply_trim_end(first, 3.0)

    assert second.start_time == pytest.approx(3.0)
    assert project.slides[0].start_time == pytest.approx(3.0)
    assert project.audio_tracks[0].start_time == pytest.approx(3.0)
    assert project.markers[0].time == pytest.approx(3.0)
    assert project.annotations[0].frame_time == pytest.approx(3.0)


def test_trim_start_ripples_clip_to_primary_track_start() -> None:
    project = _project()
    first = _clip("first", start=0.0, duration=5.0)
    second = _clip("second", start=5.0, duration=5.0)
    project.clips.extend([first, second])
    canvas = TimelineCanvas(project)

    canvas._apply_trim_start(first, 2.0)

    assert first.trim_start == pytest.approx(2.0)
    assert first.start_time == pytest.approx(0.0)
    assert second.start_time == pytest.approx(3.0)
    assert project_end_time(project) == pytest.approx(8.0)


# --- Marker mutations -------------------------------------------------------


def test_delete_marker_removes_it_and_emits_project_changed() -> None:
    project = _project()
    project.markers.extend([_marker("m-1"), _marker("m-2", at=4.0)])
    canvas = TimelineCanvas(project)
    emitted: list[bool] = []
    canvas.project_changed.connect(lambda: emitted.append(True))

    canvas._delete_marker(project.markers[0])

    assert [m.id for m in project.markers] == ["m-2"]
    assert emitted


def test_edit_marker_updates_label(monkeypatch) -> None:
    project = _project()
    marker = _marker("m-1", label="Old")
    project.markers.append(marker)
    canvas = TimelineCanvas(project)
    monkeypatch.setattr(
        editor_panels.QInputDialog, "getText", staticmethod(lambda *a, **k: ("New label", True))
    )

    canvas._edit_marker(marker)

    assert marker.label == "New label"


def test_edit_marker_empty_result_is_noop(monkeypatch) -> None:
    project = _project()
    marker = _marker("m-1", label="Old")
    project.markers.append(marker)
    canvas = TimelineCanvas(project)
    monkeypatch.setattr(
        editor_panels.QInputDialog, "getText", staticmethod(lambda *a, **k: ("", True))
    )
    emitted: list[bool] = []
    canvas.project_changed.connect(lambda: emitted.append(True))

    canvas._edit_marker(marker)

    assert marker.label == "Old"
    assert not emitted


def test_rename_clip_updates_name(monkeypatch) -> None:
    project = _project()
    clip = _clip()
    project.clips.append(clip)
    canvas = TimelineCanvas(project)
    monkeypatch.setattr(
        editor_panels.QInputDialog, "getText", staticmethod(lambda *a, **k: ("Renamed", True))
    )

    canvas._rename_clip(clip)

    assert clip.name == "Renamed"


# --- Selection --------------------------------------------------------------


def test_click_selects_clip_and_empty_click_clears() -> None:
    project = _project()
    project.clips.append(_clip(duration=2.0))
    canvas = TimelineCanvas(project)

    # Inside the clip block: track 0 starts below the 30 px ruler.
    _press(canvas, TimelineCanvas.LABEL_W + 100, TimelineCanvas.RULER_H + 20)
    assert canvas.selected_item == ("clip", "clip-1")

    # Empty area of the video track clears the selection (and seeks).
    _press(canvas, TimelineCanvas.LABEL_W + 900, TimelineCanvas.RULER_H + 20)
    assert canvas.selected_item is None


def test_click_selects_marker() -> None:
    project = _project()
    project.markers.append(_marker("m-1", at=2.0))
    canvas = TimelineCanvas(project)

    y_top = canvas._track_y(4)
    _press(canvas, TimelineCanvas.LABEL_W + 2.0 * project.zoom, y_top + 10)
    assert canvas.selected_item == ("marker", "m-1")


def test_click_annotation_selects_and_seeks_to_its_start() -> None:
    project = _project()
    project.clips.append(_clip(duration=8.0))
    project.annotations.append(
        Annotation(
            id="label-1", frame_time=2.0, ann_duration=3.0, type="rect",
            label="Optic nerve", color="#00e5ff",
        )
    )
    canvas = TimelineCanvas(project)
    seeks: list[float] = []
    canvas.seek_requested.connect(seeks.append)

    y_top = canvas._track_y(3)
    _press(canvas, TimelineCanvas.LABEL_W + 2.5 * project.zoom, y_top + 10)

    assert canvas.selected_item == ("annotation", "label-1")
    assert seeks == [2.0]


def test_timeline_canvas_ends_at_project_content() -> None:
    project = _project(zoom=100.0)
    project.clips.append(_clip(duration=5.0))
    canvas = TimelineCanvas(project)

    assert canvas.width() == TimelineCanvas.LABEL_W + 501


def test_stale_selection_cleared_on_refresh() -> None:
    project = _project()
    clip = _clip()
    project.clips.append(clip)
    canvas = TimelineCanvas(project)
    canvas.selected_item = ("clip", clip.id)

    project.clips.clear()
    canvas.refresh_geometry()

    assert canvas.selected_item is None


# --- Snap guide line ----------------------------------------------------------


def test_snap_engagement_arms_guide_indicator() -> None:
    project = _project(current_time=5.0)
    canvas = TimelineCanvas(project)

    canvas._snap_indicator_time = None
    assert canvas._snap_time(5.05, "clip", "other") == 5.0
    assert canvas._snap_indicator_time == 5.0

    canvas._snap_indicator_time = None
    assert canvas._snap_time(7.0, "clip", "other") == 7.0
    assert canvas._snap_indicator_time is None


# --- Keyboard delete ----------------------------------------------------------


def _key(canvas: TimelineCanvas, key: Qt.Key) -> None:
    event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    canvas.keyPressEvent(event)


def test_delete_key_removes_selected_clip() -> None:
    project = _project()
    project.clips.append(_clip())
    project.active_clip_id = "clip-1"
    canvas = TimelineCanvas(project)
    canvas.selected_item = ("clip", "clip-1")
    emitted: list[bool] = []
    canvas.project_changed.connect(lambda: emitted.append(True))

    _key(canvas, Qt.Key.Key_Delete)

    assert project.clips == []
    assert project.active_clip_id is None
    assert canvas.selected_item is None
    assert emitted


def test_delete_clip_ripples_later_clips_to_start() -> None:
    project = _project()
    project.clips.extend([
        _clip("first", start=0.0, duration=5.0),
        _clip("second", start=5.0, duration=5.0),
    ])
    canvas = TimelineCanvas(project)
    canvas.selected_item = ("clip", "first")

    canvas._delete_selected_item()

    assert len(project.clips) == 1
    assert project.clips[0].id == "second"
    assert project.clips[0].start_time == pytest.approx(0.0)
    assert project_end_time(project) == pytest.approx(5.0)


def test_backspace_removes_selected_marker() -> None:
    project = _project()
    project.markers.extend([_marker("m-1"), _marker("m-2", at=4.0)])
    canvas = TimelineCanvas(project)
    canvas.selected_item = ("marker", "m-1")

    _key(canvas, Qt.Key.Key_Backspace)

    assert [m.id for m in project.markers] == ["m-2"]
    assert canvas.selected_item is None


def test_delete_key_without_selection_is_noop() -> None:
    project = _project()
    project.clips.append(_clip())
    canvas = TimelineCanvas(project)
    emitted: list[bool] = []
    canvas.project_changed.connect(lambda: emitted.append(True))

    _key(canvas, Qt.Key.Key_Delete)

    assert len(project.clips) == 1
    assert not emitted


def test_delete_selected_item_audio_and_slide() -> None:
    project = _project()
    project.audio_tracks.append(
        AudioTrack(id="a1", path="/tmp/a.m4a", name="A", start_time=0.0, duration=3.0)
    )
    project.slides.append(Slide(id="s1", title="S", start_time=1.0))
    canvas = TimelineCanvas(project)

    canvas.selected_item = ("audio", "a1")
    canvas._delete_selected_item()
    assert project.audio_tracks == []

    canvas.selected_item = ("slide", "s1")
    canvas._delete_selected_item()
    assert project.slides == []


# --- Selection signal ---------------------------------------------------------


def test_selection_changed_signal_emits_on_change_only() -> None:
    project = _project()
    project.clips.append(_clip())
    canvas = TimelineCanvas(project)
    events: list[bool] = []
    canvas.selection_changed.connect(events.append)

    canvas._set_selection(("clip", "clip-1"))
    canvas._set_selection(("clip", "clip-1"))  # unchanged → no emit
    canvas._set_selection(None)

    assert events == [True, False]


# --- Floating trash delete target ---------------------------------------------


def test_trash_target_arms_and_disarms() -> None:
    trash = TrashDropTarget()
    assert trash._armed is False
    trash.set_armed(True)
    assert trash._armed is True
    trash.set_armed(False)
    assert trash._armed is False


def test_drag_drop_on_trash_deletes_dragged_item() -> None:
    project = _project()
    project.clips.append(_clip())
    project.active_clip_id = "clip-1"
    canvas = TimelineCanvas(project)
    canvas.trash_target = TrashDropTarget()
    # Simulate an in-progress drag that is hovering the trash on release.
    canvas.selected_item = ("clip", "clip-1")
    canvas._drag = ("clip", "clip-1", 0.0, 0.0)
    canvas._over_trash = True
    emitted: list[bool] = []
    canvas.project_changed.connect(lambda: emitted.append(True))

    _release(canvas, 500, 40)

    assert project.clips == []
    assert project.active_clip_id is None
    assert emitted


def test_drag_release_off_trash_keeps_item() -> None:
    project = _project()
    project.clips.append(_clip())
    canvas = TimelineCanvas(project)
    canvas.trash_target = TrashDropTarget()
    canvas.selected_item = ("clip", "clip-1")
    canvas._drag = ("clip", "clip-1", 0.0, 0.0)
    canvas._over_trash = False

    _release(canvas, 500, 40)

    assert len(project.clips) == 1  # a normal move, not a delete


def test_richtimeline_trash_visibility_follows_selection(app) -> None:
    project = _project()
    project.clips.append(_clip())
    widget = RichTimelineWidget(project)
    # isHidden() reflects the explicit show/hide state without needing a shown
    # parent window.
    assert widget.trash.isHidden()

    widget.canvas._set_selection(("clip", "clip-1"))
    assert not widget.trash.isHidden()

    widget.canvas._set_selection(None)
    assert widget.trash.isHidden()


# --- Static layer cache -------------------------------------------------------


def test_playhead_move_reuses_static_cache() -> None:
    project = _project()
    project.clips.append(_clip())
    canvas = TimelineCanvas(project)

    canvas.grab()  # forces a paint
    first = canvas._static_cache
    assert first is not None

    # Playhead motion must NOT invalidate the static layer...
    project.current_time = 3.0
    canvas.grab()
    assert canvas._static_cache is first

    # ...but moving a block must.
    project.clips[0].start_time = 2.0
    canvas.grab()
    assert canvas._static_cache is not first


def _move(canvas, x, y):
    canvas.mouseMoveEvent(QMouseEvent(
        QEvent.Type.MouseMove, QPointF(x, y), QPointF(x, y),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    ))


def test_canvas_preserves_existing_dead_space_until_an_explicit_edit():
    project = _project(clips=[_clip('a', 0, 5), _clip('b', 10, 5), _clip('c', 20, 5)])
    TimelineCanvas(project)

    assert [(c.id, c.start_time) for c in project.clips] == [
        ('a', 0), ('b', 10), ('c', 20),
    ]


def test_full_frame_slide_time_is_not_treated_as_dead_space():
    project = _project(
        clips=[_clip('left', 0, 4), _clip('right', 9, 4)],
        slides=[Slide(id='still', title='', start_time=4, duration=5, overlay=False)],
    )

    TimelineCanvas(project)

    assert [(clip.id, clip.start_time) for clip in project.clips] == [
        ('left', 0), ('right', 9),
    ]


def test_reorder_preview_moves_full_frame_slide_with_the_storyline():
    project = _project(
        clips=[_clip('left', 0, 4), _clip('right', 9, 4)],
        slides=[Slide(id='still', title='', start_time=4, duration=5, overlay=False)],
    )
    canvas = TimelineCanvas(project)

    canvas._preview_clip_move('right', 0)

    # The slide is a storyline item: it follows 'left' instead of keeping 4-9.
    assert canvas._clip_preview_positions == {'right': 0, 'left': 4}
    assert canvas._slide_preview_positions == {'still': 8}


@pytest.mark.parametrize('grab_offset', [0.2, 4.8])
def test_drag_reorders_compact_storyline_from_pointer(grab_offset):
    project = _project(clips=[_clip('a', 0, 5), _clip('b', 5, 5), _clip('c', 10, 5)])
    canvas = TimelineCanvas(project)
    y = canvas._track_y(0) + 20
    x = canvas.LABEL_W + grab_offset * project.zoom
    _press(canvas, x, y)
    drop_x = canvas.LABEL_W + 9 * project.zoom
    _move(canvas, drop_x, y)

    assert canvas._clip_preview_positions == {'b': 0, 'a': 5, 'c': 10}
    assert [c.start_time for c in project.clips] == [0, 5, 10]

    _release(canvas, drop_x, y)
    assert [(c.id, c.start_time) for c in project.clips] == [
        ('b', 0), ('a', 5), ('c', 10),
    ]


def test_long_clip_uses_pointer_to_choose_storyline_position():
    project = _project(clips=[_clip('a', 0, 20), _clip('b', 20, 1), _clip('c', 21, 1)])
    canvas = TimelineCanvas(project)
    y = canvas._track_y(0) + 20
    _press(canvas, canvas.LABEL_W + 100, y)
    _move(canvas, canvas.LABEL_W + 500, y)
    assert canvas._clip_preview_positions == {'a': 0, 'b': 20, 'c': 21}
    _release(canvas, canvas.LABEL_W + 500, y)
    assert [(c.id, c.start_time) for c in project.clips] == [
        ('a', 0), ('b', 20), ('c', 21),
    ]


def test_drag_can_return_without_an_edit():
    project = _project(clips=[_clip('a', 0, 5), _clip('b', 5, 5)])
    canvas = TimelineCanvas(project)
    y = canvas._track_y(0) + 20
    x = canvas.LABEL_W + 100
    _press(canvas, x, y)
    _move(canvas, x, y - 20)
    assert canvas._clip_preview_start is not None
    _move(canvas, x + 800, y)
    _move(canvas, x, y)
    _release(canvas, x, y)
    assert [(c.id, c.start_time) for c in project.clips] == [('a', 0), ('b', 5)]


def test_reorder_left_closes_unoccupied_gaps():
    project = _project(clips=[_clip('a', 0, 5), _clip('b', 5, 3), _clip('c', 20, 2)])
    canvas = TimelineCanvas(project)
    y = canvas._track_y(0) + 20
    x = canvas.LABEL_W + 6 * project.zoom
    _press(canvas, x, y)
    _move(canvas, x - 500, y)
    _release(canvas, x - 500, y)
    assert [(c.id, c.start_time) for c in project.clips] == [
        ('b', 0), ('a', 3), ('c', 8),
    ]


def test_overlapping_labels_are_separately_visible_and_clickable():
    project = _project(clips=[_clip()], annotations=[
        Annotation(id=str(i), frame_time=1, ann_duration=3, type='rect',
                   label=f'Label {i}', color='#fff', visible=i != 1)
        for i in range(3)
    ])
    canvas = TimelineCanvas(project)
    for i in range(3):
        y = canvas._track_y(3) + i * canvas.TRACK_H + 20
        _press(canvas, canvas.LABEL_W + 2 * project.zoom, y)
        assert canvas.selected_item == ('annotation', str(i))
    assert canvas._track_y(4) >= canvas._track_y(3) + 3 * canvas.TRACK_H


def test_repeated_splits_keep_source_name():
    project = _project(clips=[_clip()])
    widget = RichTimelineWidget(project)
    for t in [2, 4, 6]:
        project.current_time = t
        widget._cut_active_clip()
    assert [c.name for c in project.clips] == ['Example'] * 4


def test_mouse_wheel_scrolls_timeline_horizontally():
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QWheelEvent
    project = _project(clips=[_clip(duration=60)])
    widget = RichTimelineWidget(project)
    widget.resize(900, 400)
    widget.show()
    QApplication.processEvents()
    event = QWheelEvent(QPointF(200, 100), QPointF(200, 100), QPoint(), QPoint(0, -120),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget.scroll.viewport(), event)
    assert widget.scroll.horizontalScrollBar().value() > 0
    assert project.current_time == 0
    widget.close()


def test_escape_cancels_reorder_without_moving_clips():
    project = _project(clips=[_clip('a', 0, 5), _clip('b', 5, 5)])
    canvas = TimelineCanvas(project)
    y = canvas._track_y(0) + 20
    x = canvas.LABEL_W + 100
    _press(canvas, x, y)
    _move(canvas, x + 600, y)
    _key(canvas, Qt.Key.Key_Escape)
    _release(canvas, x + 600, y)
    assert [(c.id, c.start_time) for c in project.clips] == [('a', 0), ('b', 5)]


def test_split_removes_accumulated_legacy_continuation_suffix():
    clip = _clip()
    clip.name = 'Example (cont.) (cont.)'
    project = _project(clips=[clip], current_time=5)
    RichTimelineWidget(project)._cut_active_clip()
    assert [c.name for c in project.clips] == ['Example', 'Example']


def test_short_split_clips_do_not_overlap_their_click_targets():
    project = _project(zoom=10, clips=[_clip('a', 0, 1), _clip('b', 1, 1), _clip('c', 2, 1)])
    canvas = TimelineCanvas(project)
    y = canvas._track_y(0) + 20
    for i, clip in enumerate(project.clips):
        _press(canvas, canvas.LABEL_W + (i + 0.5) * project.zoom, y)
        assert canvas.selected_item == ('clip', clip.id)
        assert canvas._drag[0] == 'clip'  # narrow clips are not all trim handles
        _release(canvas, canvas.LABEL_W + (i + 0.5) * project.zoom, y)


def test_clip_drag_scrolls_at_viewport_edge_and_stops_on_cancel():
    project = _project(clips=[_clip('a', 0, 5), _clip('b', 5, 55)])
    widget = RichTimelineWidget(project)
    widget.resize(900, 400)
    widget.show()
    QApplication.processEvents()
    canvas = widget.canvas
    y = canvas._track_y(0) + 20
    _press(canvas, canvas.LABEL_W + 100, y)
    viewport = widget.scroll.viewport()
    from PySide6.QtCore import QPoint
    pointer = viewport.mapToGlobal(QPoint(viewport.width() - 4, y))
    local = canvas.mapFromGlobal(pointer)
    canvas.mouseMoveEvent(QMouseEvent(
        QEvent.Type.MouseMove, QPointF(local), QPointF(pointer),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    ))
    before = widget.scroll.horizontalScrollBar().value()
    canvas._autoscroll_clip_drag()
    assert widget.scroll.horizontalScrollBar().value() > before
    assert canvas._clip_scroll_timer.isActive()
    _key(canvas, Qt.Key.Key_Escape)
    assert not canvas._clip_scroll_timer.isActive()
    widget.close()


@pytest.mark.parametrize('snap_enabled', [True, False])
def test_video_storyline_stays_magnetic_when_snap_toggle_changes(snap_enabled):
    project = _project(clips=[_clip('moving', 0, 2), _clip('next', 2, 2)])
    canvas = TimelineCanvas(project)
    canvas.snap_enabled = snap_enabled
    y = canvas._track_y(0) + 20
    _press(canvas, canvas.LABEL_W + 100, y)
    x = canvas.LABEL_W + 350
    canvas.mouseMoveEvent(QMouseEvent(
        QEvent.Type.MouseMove, QPointF(x, y), QPointF(x, y),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    ))
    assert canvas._clip_preview_positions == {'next': 0, 'moving': 2}
    _release(canvas, x, y)
    assert [(clip.id, clip.start_time) for clip in project.clips] == [
        ('next', 0), ('moving', 2),
    ]


def test_drag_beyond_end_previews_append_then_escape_restores_order():
    project = _project(clips=[_clip('a', 0, 2)])
    canvas = TimelineCanvas(project)
    original_width = canvas.width()
    y = canvas._track_y(0) + 20
    _press(canvas, canvas.LABEL_W + 100, y)
    _move(canvas, canvas.LABEL_W + 500, y)
    assert canvas.width() == original_width
    assert canvas._clip_preview_positions == {'a': 0}
    _key(canvas, Qt.Key.Key_Escape)
    assert canvas.width() == original_width
    assert project.clips[0].start_time == 0


# --- NE-014: view changes and edits are separate signals --------------------


def _signal_counts(canvas: TimelineCanvas) -> dict[str, int]:
    counts = {"edit": 0, "view": 0}
    canvas.project_changed.connect(lambda: counts.__setitem__("edit", counts["edit"] + 1))
    canvas.view_changed.connect(lambda: counts.__setitem__("view", counts["view"] + 1))
    return counts


def test_clicking_a_clip_reports_a_view_change_not_an_edit() -> None:
    project = _project(clips=[_clip("first", 0, 5), _clip("second", 5, 5)], active_clip_id="first")
    canvas = TimelineCanvas(project)
    counts = _signal_counts(canvas)
    y = canvas._track_y(0) + 20

    _press(canvas, canvas.LABEL_W + 750, y)
    _release(canvas, canvas.LABEL_W + 750, y)
    assert project.active_clip_id == "second"
    assert counts == {"edit": 0, "view": 1}

    _press(canvas, canvas.LABEL_W + 750, y)   # already active: nothing changed
    _release(canvas, canvas.LABEL_W + 750, y)
    assert counts == {"edit": 0, "view": 1}


def test_a_drag_reports_one_edit_only_if_something_moved() -> None:
    project = _project(clips=[_clip("first", 0, 5), _clip("second", 5, 5)], active_clip_id="first")
    canvas = TimelineCanvas(project)
    canvas.snap_enabled = False
    counts = _signal_counts(canvas)
    y = canvas._track_y(0) + 20
    tail = canvas.LABEL_W + 498

    _press(canvas, tail, y)
    _move(canvas, canvas.LABEL_W + 300, y)
    _move(canvas, canvas.LABEL_W + 500, y)
    _release(canvas, canvas.LABEL_W + 500, y)
    assert counts["edit"] == 0

    _press(canvas, tail, y)
    _move(canvas, canvas.LABEL_W + 300, y)
    _release(canvas, canvas.LABEL_W + 300, y)
    assert project.clips[0].trim_end == pytest.approx(3.0)
    assert counts["edit"] == 1


@pytest.mark.parametrize("handle, label", [(2, "Start"), (498, "End")])
def test_trim_preview_rewinds_once_per_move_and_escape_restores_project(monkeypatch, handle, label):
    project = _project(clips=[_clip("a", 0, 5), _clip("b", 5, 5)], current_time=9.9, active_clip_id="a",
                       markers=[_marker(at=6)], annotations=[
                           Annotation("mask", 3, 5, "redact", "", "#000")
                       ])
    timeline = RichTimelineWidget(project)
    canvas = timeline.canvas
    counts = _signal_counts(canvas)
    before = project.to_dict()
    restore = project.restore_timeline_positions
    calls = []

    def track(positions):
        calls.append(positions)
        restore(positions)

    monkeypatch.setattr(project, "restore_timeline_positions", track)
    y = canvas._track_y(0) + 20
    _press(canvas, canvas.LABEL_W + handle, y)
    for x in (200, 300):
        _move(canvas, canvas.LABEL_W + x, y)
    assert len(calls) == 2
    assert timeline.time_label.text() == f"{label} 3.000 s"
    assert project.markers[0].time < 6
    _key(canvas, Qt.Key.Key_Escape)
    _release(canvas, canvas.LABEL_W + 300, y)
    assert counts["edit"] == 0
    assert project.current_time == 9.9
    assert "/" in timeline.time_label.text()
    assert project.to_dict() == before


@pytest.mark.parametrize("key", [Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight])
def test_keyboard_trim_preserves_redaction_across_retimed_cut(key):
    first = _clip("a", 0, 10)
    first.speed = 2
    mask = Annotation("mask", 3, 4, "redact", "", "#000")
    project = _project(clips=[first, _clip("b", 5, 5)], annotations=[mask], current_time=2)
    canvas = TimelineCanvas(project)
    counts = _signal_counts(canvas)
    _key(canvas, key)
    if key == Qt.Key.Key_BracketLeft:
        assert (first.trim_start, project.current_time, mask.frame_time) == (4, 0, 1)
    else:
        assert (first.trim_end, project.current_time, mask.frame_time) == (4, 2, 2)
    cut = project.clips[1].start_time
    assert cut == first.display_duration
    assert mask.is_visible_at(cut) and mask.is_visible_at(cut + 2)
    assert canvas.selected_item == ("clip", first.id)
    _key(canvas, key)  # Now at a boundary.
    assert counts["edit"] == 1


def test_trimming_a_clip_preserves_gap_and_alignment_of_later_redaction():
    mask = Annotation("mask", 10, 1, "redact", "", "#000")
    project = _project(clips=[_clip("a", 0, 5), _clip("b", 10, 5)], annotations=[mask])
    canvas = TimelineCanvas(project)
    y = canvas._track_y(0) + 20
    _press(canvas, canvas.LABEL_W + 498, y)
    _move(canvas, canvas.LABEL_W + 300, y)
    _release(canvas, canvas.LABEL_W + 300, y)
    assert project.clips[1].start_time == mask.frame_time == 8


def test_trim_drag_ignores_competing_split_or_delete():
    project = _project(clips=[_clip()], current_time=1)
    timeline = RichTimelineWidget(project)
    canvas = timeline.canvas
    _press(canvas, canvas.LABEL_W + 998, canvas.RULER_H + 20)
    _move(canvas, canvas.LABEL_W + 400, canvas.RULER_H + 20)
    timeline._cut_active_clip()
    _key(canvas, Qt.Key.Key_Delete)
    _key(canvas, Qt.Key.Key_Escape)
    assert project.clips == [_clip()]


def test_trim_start_keeps_new_playhead_in_view():
    project = _project(clips=[_clip(duration=600)], current_time=550)
    timeline = RichTimelineWidget(project)
    timeline.resize(960, 320)
    timeline.show()
    QApplication.processEvents()
    bar = timeline.scroll.horizontalScrollBar()
    bar.setValue(55000)
    assert bar.value() > 0
    _key(timeline.canvas, Qt.Key.Key_BracketLeft)
    assert bar.value() <= timeline.canvas.LABEL_W
    timeline.close()


def test_context_trim_only_available_for_clip_under_playhead(monkeypatch):
    project = _project(clips=[_clip("a", 0, 5), _clip("b", 5, 5)], current_time=5.01)
    canvas = TimelineCanvas(project)

    class TrimMenu(editor_panels.QMenu):
        def exec(self, _pos):
            start, end = [a for a in self.actions() if a.text().startswith("Trim")]
            assert not end.isEnabled()  # Would leave less than MIN_SPLIT.
            assert start.isEnabled() == (canvas.selected_item == ("clip", "b"))
            return start if start.isEnabled() else None

    monkeypatch.setattr(editor_panels, "QMenu", TrimMenu)
    for offset in (200, 700):
        pos = QPoint(canvas.LABEL_W + offset, canvas.RULER_H + 20)
        canvas.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, pos))
    assert project.clips[0].trim_end == 5
    assert project.clips[1].trim_start == pytest.approx(0.01)


def _mixed_canvas() -> tuple[ProjectState, TimelineCanvas, dict[str, int]]:
    project = _project(
        clips=[_clip("first", 0, 5), _clip("second", 5, 5)],
        active_clip_id="first",
        audio_tracks=[AudioTrack(id="voice", path="/tmp/v.m4a", name="Voice", start_time=2.13, duration=3.0)],
        slides=[Slide(id="slide", title="Note", start_time=6.37, duration=2.0, overlay=True)],
    )
    canvas = TimelineCanvas(project)
    canvas.snap_enabled = False
    canvas.resize(1400, 400)
    return project, canvas, _signal_counts(canvas)


def _block_center(canvas: TimelineCanvas, kind: str) -> tuple[float, float]:
    for x in range(int(canvas.LABEL_W), 1400, 4):
        for y in range(canvas.RULER_H, 400, 4):
            hit = canvas._hit_block(x, y)
            if hit is not None and hit[0] == kind:
                return float(x + 20), float(y + 2)
    raise AssertionError(f"no {kind} block found")


@pytest.mark.parametrize("kind, read", [
    ("audio", lambda project: project.audio_tracks[0].start_time),
    ("slide", lambda project: project.slides[0].start_time),
])
def test_audio_and_slide_drags_report_one_edit_only_if_they_moved(kind, read) -> None:
    project, canvas, counts = _mixed_canvas()
    x, y = _block_center(canvas, kind)
    before = read(project)

    _press(canvas, x, y)
    _release(canvas, x, y)
    assert counts["edit"] == 0, "a click is not an edit"

    # Out and back to the press pixel: at most float noise is left behind,
    # and whether any is depends on where in the block the press landed.
    noisy = 0
    for offset in range(0, 150, 7):
        _press(canvas, x + offset, y)
        for step in (37, 91, 13, 0):
            _move(canvas, x + offset + step, y)
        _release(canvas, x + offset, y)
        noisy += read(project) != before
        assert read(project) == pytest.approx(before, abs=1e-9)
    assert noisy, "expected at least one round trip to leave float noise"
    assert counts["edit"] == 0

    _press(canvas, x, y)
    _move(canvas, x + 100, y)
    _release(canvas, x + 100, y)
    assert read(project) == pytest.approx(before + 1.0)
    assert counts["edit"] == 1


def test_an_edit_whose_release_was_lost_is_reported_on_the_next_press() -> None:
    project, canvas, counts = _mixed_canvas()
    y = canvas._track_y(0) + 20

    _press(canvas, canvas.LABEL_W + 498, y)        # first clip's tail handle
    _move(canvas, canvas.LABEL_W + 300, y)         # trimmed; release never arrives
    assert project.clips[0].trim_end == pytest.approx(3.0)
    assert counts["edit"] == 0

    _press(canvas, canvas.LABEL_W + 100, y)
    assert counts["edit"] == 1
    _release(canvas, canvas.LABEL_W + 100, y)
    assert counts["edit"] == 1


def test_replacing_the_project_mid_drag_does_not_report_an_edit() -> None:
    project, canvas, counts = _mixed_canvas()
    y = canvas._track_y(0) + 20

    _press(canvas, canvas.LABEL_W + 498, y)
    _move(canvas, canvas.LABEL_W + 300, y)
    canvas.set_project(_project(clips=[_clip("other", 0, 8)]))
    _press(canvas, canvas.LABEL_W + 100, y)
    _release(canvas, canvas.LABEL_W + 100, y)

    assert counts["edit"] == 0


# --- NE-028 timeline polish -------------------------------------------------


def test_edit_marker_with_unchanged_text_is_not_an_edit(monkeypatch) -> None:
    project = _project()
    marker = _marker("m-1", label="Same")
    project.markers.append(marker)
    canvas = TimelineCanvas(project)
    counts = _signal_counts(canvas)
    monkeypatch.setattr(
        editor_panels.QInputDialog, "getText", staticmethod(lambda *a, **k: ("  Same ", True))
    )

    canvas._edit_marker(marker)

    assert marker.label == "Same"
    assert counts == {"edit": 0, "view": 0}


def test_rename_clip_with_unchanged_name_is_not_an_edit(monkeypatch) -> None:
    project = _project()
    clip = _clip()
    project.clips.append(clip)
    canvas = TimelineCanvas(project)
    counts = _signal_counts(canvas)
    monkeypatch.setattr(
        editor_panels.QInputDialog, "getText", staticmethod(lambda *a, **k: (clip.name, True))
    )

    canvas._rename_clip(clip)

    assert counts["edit"] == 0


def test_clip_speed_retimes_overlays_and_keeps_the_source_trim():
    clip = _clip(start=2.0)
    clip.trim_start, clip.trim_end = 3.0, 7.0
    following = _clip("next", start=8.0)
    gap = Slide("gap", "Inserted", duration=2.0, start_time=6.0, insert=True)
    track = AudioTrack("voice", "voice.wav", "Narration", start_time=3.0, duration=2.0)
    redaction = Annotation("r", 3.0, 3.5, "redact", "Redaction", "#000")
    mask = Annotation("m", 3.5, 1.5, "tracked-mask", "Mask", "#fff", mask_frames=[
        {"time": 3.5, "mask_path": "one.png"}, {"time": 5.0, "mask_path": "two.png"},
    ])
    marker = TimelineMarker("marker", 4.0, "Moment")
    narration_caption = TranscriptSegment("linked", "voice", 3.5, 4.5, "Narration")
    time_caption = TranscriptSegment("unlinked", None, 3.5, 4.5, "Frame")
    project = _project(clips=[clip, following], slides=[gap], audio_tracks=[track],
                       annotations=[redaction, mask], markers=[marker],
                       transcript_segments=[narration_caption, time_caption], current_time=4.0)
    assert project.set_clip_speed(clip, 2.0)
    assert (clip.trim_start, clip.trim_end, clip.display_duration) == (3.0, 7.0, 2.0)
    assert clip.source_time_at(3.0) == 5.0
    assert clip.timeline_time_at(5.0) == 3.0
    assert (gap.start_time, gap.duration, following.start_time) == (4.0, 2.0, 6.0)
    assert [project.current_time, marker.time] == [3.0, 3.0]
    assert (redaction.frame_time, redaction.ann_duration) == (2.5, 2.0)
    assert (mask.frame_time, mask.ann_duration) == (2.75, 0.75)
    assert [frame["time"] for frame in mask.mask_frames] == [2.75, 3.5]
    assert (track.start_time, track.duration) == (2.5, 2.0)
    assert (narration_caption.start_time, narration_caption.end_time) == (3.0, 4.0)
    assert (time_caption.start_time, time_caption.end_time) == (2.75, 3.25)

    data = project.to_dict()
    restored = ProjectState.from_dict(data)
    assert data["schema_version"] == restored.loaded_schema_version == 2
    assert restored.clips[0].speed == 2.0
    assert restored.to_dict() == data
    assert project.set_clip_speed(clip, 1.0)
    assert project.to_dict()["schema_version"] == 1
    assert (redaction.frame_time, redaction.ann_duration, following.start_time) == (3.0, 3.5, 8.0)
    for saved_clip in data["clips"]:
        del saved_clip["speed"]
    data["schema_version"] = 1
    assert ProjectState.from_dict(data).clips[0].effective_speed == 1.0


def test_clip_speed_menu_applies_one_edit_and_disables_for_images(monkeypatch):
    clip = _clip(duration=8.0)
    project = _project(clips=[clip])
    canvas = TimelineCanvas(project)
    counts = _signal_counts(canvas)
    chosen_text = "0.5×"

    class SpeedMenu(editor_panels.QMenu):
        submenu = None

        def addMenu(self, title):  # noqa: N802
            self.submenu = super().addMenu(title)
            return self.submenu

        def exec(self, _pos):
            if clip.media_type == "image":
                assert self.submenu is None
                return None
            assert self.submenu.title() == "Clip Speed"
            actions = self.submenu.actions()
            checked, = [action for action in actions if action.isChecked()]
            assert checked.text().split()[0] == f"{clip.effective_speed:g}×"
            return next(action for action in actions if action.text() == chosen_text)

    monkeypatch.setattr(editor_panels, "QMenu", SpeedMenu)
    pos = QPoint(canvas.LABEL_W + 40, canvas.RULER_H + 20)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, pos)
    canvas.contextMenuEvent(event)
    assert clip.display_duration == 16.0 and counts["edit"] == 1
    canvas.contextMenuEvent(event)
    assert counts["edit"] == 1  # Re-selecting speed does not add an undo entry.
    chosen_text = "1× (Normal)"
    canvas.contextMenuEvent(event)
    assert clip.display_duration == 8.0 and counts["edit"] == 2
    clip.media_type = "image"
    canvas.contextMenuEvent(event)
    assert counts["edit"] == 2


def test_trim_and_splits_map_retimed_timeline_seconds_to_source_seconds():
    clip = _clip(duration=10.0)
    clip.speed = 2.0
    project = _project(clips=[clip])
    timeline = RichTimelineWidget(project)
    timeline.canvas._apply_trim_start(clip, 1.0)
    assert clip.trim_start == 2.0
    timeline.canvas._apply_trim_end(clip, 3.0)
    assert clip.trim_end == 8.0
    project.current_time = 1.5
    timeline._cut_active_clip()
    left, right = project.clips
    assert (left.trim_end, right.trim_start, right.start_time, right.speed) == (5.0, 5.0, 1.5, 2.0)
    project.split_clip_for_gap(right, 2.0, 3.0)
    assert project.clips[2].start_time == 5.0
    assert project.clips[2].trim_start == 6.0 and project.clips[2].speed == 2.0


def _label(ann_id: str = "ann-1", at: float = 1.0, duration: float = 2.0) -> Annotation:
    return Annotation(id=ann_id, frame_time=at, ann_duration=duration, type="text",
                      label="Note", color="#fff")


def test_delete_key_removes_selected_annotation_as_one_edit() -> None:
    project = _project(clips=[_clip(duration=10)], annotations=[_label("a"), _label("b", 5)])
    project.selected_annotation_id = "a"
    canvas = TimelineCanvas(project)
    counts = _signal_counts(canvas)
    canvas._set_selection(("annotation", "a"))

    _key(canvas, Qt.Key.Key_Delete)

    assert [a.id for a in project.annotations] == ["b"]
    assert canvas.selected_item is None
    assert project.selected_annotation_id is None
    assert counts == {"edit": 1, "view": 0}


def test_trash_control_removes_selected_annotation(app) -> None:
    project = _project(clips=[_clip(duration=10)], annotations=[_label("a")])
    widget = RichTimelineWidget(project)
    widget.canvas._set_selection(("annotation", "a"))

    widget._delete_selection()

    assert project.annotations == []


def test_deleting_an_annotation_keeps_another_selected_annotation_id() -> None:
    project = _project(clips=[_clip(duration=10)], annotations=[_label("a"), _label("b", 5)])
    project.selected_annotation_id = "b"
    canvas = TimelineCanvas(project)
    canvas._set_selection(("annotation", "a"))

    canvas._delete_selected_item()

    assert project.selected_annotation_id == "b"


def test_dragging_on_empty_timeline_scrubs_the_playhead() -> None:
    from PySide6.QtTest import QTest

    project = _project(clips=[_clip(duration=10)])
    canvas = TimelineCanvas(project)
    counts = _signal_counts(canvas)
    seeks: list[float] = []
    previews = []
    canvas.scrub_requested.connect(previews.append)
    canvas.scrub_finished.connect(seeks.append)
    y = canvas.RULER_H // 2   # ruler: no item there

    _press(canvas, canvas.LABEL_W + 100, y)
    _move(canvas, canvas.LABEL_W + 200, y)
    _move(canvas, canvas.LABEL_W + 350, y)
    assert previews == [1.0]  # only the immediate press so far
    assert seeks == []
    # Wait for the queued preview, allowing for a busy hosted runner.
    for _ in range(100):
        if len(previews) >= 2:
            break
        QTest.qWait(10)
    assert previews == pytest.approx([1.0, 3.5])
    _move(canvas, canvas.LABEL_W + 360, y)
    _release(canvas, canvas.LABEL_W + 420, y)  # no final mouse-move event
    QTest.qWait(70)  # no stale queued seek after release

    assert previews == pytest.approx([1.0, 3.5])
    assert seeks == pytest.approx([4.2])
    assert counts == {"edit": 0, "view": 0}
    assert canvas._drag is None


def test_pending_scrub_is_cancelled_when_opening_another_project() -> None:
    from PySide6.QtTest import QTest

    canvas = TimelineCanvas(_project(clips=[_clip(duration=10)]))
    seeks = []
    cancelled = []
    canvas.scrub_requested.connect(seeks.append)
    canvas.scrub_cancelled.connect(lambda: cancelled.append(True))
    y = canvas.RULER_H // 2
    _press(canvas, canvas.LABEL_W + 100, y)
    _move(canvas, canvas.LABEL_W + 200, y)
    canvas.set_project(_project(clips=[_clip(duration=10)]))
    QTest.qWait(70)
    assert seeks == [1.0]
    assert cancelled == [True]


def test_scrub_release_requests_exact_seek_even_at_same_position() -> None:
    canvas = TimelineCanvas(_project(clips=[_clip(duration=10)]))
    canvas.scrub_requested.connect(lambda time_s: setattr(canvas.project, "current_time", time_s))
    releases = []
    canvas.scrub_finished.connect(releases.append)
    y = canvas.RULER_H // 2
    _press(canvas, canvas.LABEL_W + 100, y)
    assert canvas.project.current_time == 1.0
    _release(canvas, canvas.LABEL_W + 100, y)
    assert releases == [1.0]


def test_scrub_is_clamped_to_the_project_end() -> None:
    project = _project(clips=[_clip(duration=4)])
    canvas = TimelineCanvas(project)
    seeks: list[float] = []
    canvas.scrub_finished.connect(seeks.append)
    y = canvas.RULER_H // 2

    _press(canvas, canvas.LABEL_W + 100, y)
    _move(canvas, canvas.LABEL_W + 900, y)
    _release(canvas, canvas.LABEL_W + 900, y)

    assert seeks[-1] == pytest.approx(4.0)


def test_dragging_a_clip_does_not_scrub() -> None:
    project = _project(clips=[_clip("a", 0, 5), _clip("b", 5, 5)])
    canvas = TimelineCanvas(project)
    canvas.snap_enabled = False
    seeks: list[float] = []
    canvas.seek_requested.connect(seeks.append)
    y = canvas._track_y(0) + 20

    _press(canvas, canvas.LABEL_W + 250, y)
    _move(canvas, canvas.LABEL_W + 300, y)
    _release(canvas, canvas.LABEL_W + 300, y)

    assert seeks == []


def test_audio_drag_end_edge_snaps_to_the_playhead() -> None:
    project = _project(
        clips=[_clip(duration=10)],
        audio_tracks=[AudioTrack(id="v", path="v.wav", name="V", start_time=0, duration=2)],
    )
    project.current_time = 6.0
    canvas = TimelineCanvas(project)
    y = canvas._track_y(1) + 20
    # Grab the middle of the 2 s track (offset 1 s), drop so the END is 3 px past 6 s.
    _press(canvas, canvas.LABEL_W + 100, y)
    _move(canvas, canvas.LABEL_W + 500 + 3, y)   # pointer 5.03 s -> start 4.03, end 6.03
    track = project.audio_tracks[0]

    assert track.start_time == pytest.approx(4.0)
    assert canvas._snap_indicator_time == pytest.approx(6.0)
    _release(canvas, canvas.LABEL_W + 503, y)


def test_slide_drag_end_edge_snaps_and_shift_bypasses() -> None:
    project = _project(clips=[_clip(duration=10)], slides=[Slide(id="s", title="S", start_time=0, duration=2)])
    project.current_time = 6.0
    canvas = TimelineCanvas(project)
    y = canvas._slide_block_rect(project.slides[0], 100).center().y()
    _press(canvas, canvas.LABEL_W + 100, y)
    _move(canvas, canvas.LABEL_W + 503, y)

    assert project.slides[0].start_time == pytest.approx(4.0)
    _release(canvas, canvas.LABEL_W + 503, y)

    shifted = _project(clips=[_clip(duration=10)], slides=[Slide(id="s", title="S", start_time=0, duration=2)])
    shifted.current_time = 6.0
    canvas = TimelineCanvas(shifted)
    _press(canvas, canvas.LABEL_W + 100, y)
    canvas.mouseMoveEvent(QMouseEvent(
        QEvent.Type.MouseMove, QPointF(canvas.LABEL_W + 503, y), QPointF(canvas.LABEL_W + 503, y),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier,
    ))
    assert shifted.slides[0].start_time == pytest.approx(4.03)
