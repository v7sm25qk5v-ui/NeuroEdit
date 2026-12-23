"""NE-028: timeline polish items that need the main window or the theme."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QPushButton, QStyle, QStyleOptionSlider, QWidget  # noqa: E402

from neuroedit_desktop.models import Annotation, ProjectState, VideoClip  # noqa: E402
from neuroedit_desktop.ui import editor_panels, styles  # noqa: E402
from neuroedit_desktop.ui import main_window  # noqa: E402
from neuroedit_desktop.ui.editor_panels import RichTimelineWidget, TimelineCanvas  # noqa: E402
from neuroedit_desktop.ui.labels_panel import LabelsPanel  # noqa: E402
from neuroedit_desktop.ui.tutorial import TutorialCard  # noqa: E402
from test_main_window_headless import _review_state, app, reviewed, window  # noqa: E402, F401


def test_drop_prompt_tracks_last_clip_deletion(window, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(window, "_sync_player_to_timeline", lambda **_kwargs: None)
    prompt = window.video_view.drop_prompt
    assert not prompt.isHidden()
    clip = window.project.add_clip(tmp_path / "a.mov", duration=2, width=100, height=100)
    window._mark_dirty()
    assert prompt.isHidden()
    window.timeline.canvas._set_selection(("clip", clip.id))
    window.timeline.canvas._delete_selected_item()
    assert not prompt.isHidden()


def test_media_list_shows_first_three_clips_and_collapses_when_empty(window, app, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(window, "_sync_player_to_timeline", lambda **_kwargs: None)
    window.resize(1440, 900)
    window.show()
    media = window.media_panel
    jump = next(b for b in media.findChildren(QPushButton) if b.text() == "Jump to Selected Clip")
    assert media.clip_list.isHidden() and jump.isHidden()
    for name in ("Exposure", "Dissection", "Final view"):
        window.project.add_clip(tmp_path / f"{name}.mp4", duration=6, width=640, height=360)
    media.refresh()
    app.processEvents()
    assert media.clip_list.isVisible() and jump.isVisible()
    assert media.clip_list.verticalScrollBar().maximum() == 0
    assert media._selected_clip_id() == window.project.active_clip_id
    media.clip_list.setCurrentRow(0)
    QTest.keyClick(media.clip_list, Qt.Key.Key_Down)
    QTest.keyClick(jump, Qt.Key.Key_Space)
    assert window.project.current_time == 6
    window.project.clips.clear()
    media.refresh()
    assert media.clip_list.isHidden() and jump.isHidden()


def test_short_timeline_fills_viewport_and_clamps_scrubbing(app):  # noqa: F811
    timeline = RichTimelineWidget(ProjectState())
    timeline.show()
    try:
        for width in (900, 1280):
            timeline.resize(width, 380)
            app.processEvents()
            canvas = timeline.canvas
            assert canvas.width() == timeline.scroll.viewport().width()
            assert canvas._scrub_time(canvas.width() - 1) == timeline.project.duration
    finally:
        timeline.close()


def test_keyboard_select_seek_and_split(reviewed, app):  # noqa: F811
    reviewed.show()
    reviewed.activateWindow()
    canvas = reviewed.timeline.canvas
    canvas.setFocus()
    app.processEvents()
    assert canvas.focusPolicy() & Qt.FocusPolicy.TabFocus
    first, second = reviewed.project.clips
    QTest.keyClick(canvas, Qt.Key.Key_Down)
    assert canvas.selected_item == ("clip", first.id)
    QTest.keyClick(canvas, Qt.Key.Key_Down)
    assert canvas.selected_item == ("clip", second.id)
    assert second.name in canvas.accessibleName()
    assert reviewed.project.current_time == second.start_time
    QTest.keyClick(canvas, Qt.Key.Key_Up)
    assert canvas.selected_item == ("clip", first.id)
    for _ in range(3):
        QTest.keyClick(canvas, Qt.Key.Key_Right)
    QTest.keyClick(canvas, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
    assert len(reviewed.project.clips) == 3
    assert first.trim_end == pytest.approx(0.1)


@pytest.mark.parametrize("key", [Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight])
def test_trim_to_playhead_is_one_undoable_review_edit(reviewed, key):  # noqa: F811
    canvas = reviewed.timeline.canvas
    reviewed.project.current_time = 4
    QTest.keyClick(canvas, key)
    assert _review_state(reviewed) == (False, False, False, False, 2, 0)
    first, second = reviewed.project.clips
    assert first.display_duration == second.start_time == (6 if key == Qt.Key.Key_BracketLeft else 4)
    reviewed.undo()
    assert reviewed.project.clips[1].start_time == 10
    assert _review_state(reviewed) == (True, True, True, True, 1, 1)


def test_fade_controls_share_the_timeline_menu(reviewed):  # noqa: F811
    timeline = reviewed.timeline
    menu = timeline.fades_btn.menu()
    assert menu.isAncestorOf(timeline.fade_in_input)
    assert menu.isAncestorOf(timeline.fade_out_input)
    assert menu.isAncestorOf(timeline.fade_color_combo)
    timeline.fade_in_input.setValue(0.5)
    assert reviewed.project.active_clip.fade_in == 0.5


@pytest.mark.parametrize("fps, speed", [(25, 1), (30, 1), (60, 1), (60, 2), (25, 0.5)])
def test_frame_steps_follow_source_clock(reviewed, monkeypatch, fps, speed):  # noqa: F811
    monkeypatch.setattr(main_window, "source_fps", lambda _path: fps)
    clip = reviewed.project.clips[0]
    clip.speed = speed
    clip.trim_start = 2
    reviewed.project.current_time = 2
    reviewed._step_frame(1)
    assert reviewed.project.current_time == pytest.approx(2 + 1 / (fps * speed))
    reviewed._step_frame(-1)
    assert reviewed.project.current_time == pytest.approx(2)


def test_frame_step_left_across_cut_uses_preceding_clip_rate(reviewed, monkeypatch):  # noqa: F811
    monkeypatch.setattr(main_window, "source_fps", lambda path: 60 if path.stem == "first" else 25)
    reviewed.project.current_time = 10
    reviewed._step_frame(-1)
    assert reviewed.project.current_time == pytest.approx(10 - 1 / 60)
    reviewed._step_frame(1)
    assert reviewed.project.current_time == pytest.approx(10)
    reviewed._step_frame(1)
    assert reviewed.project.current_time == pytest.approx(10 + 1 / 25)


def test_guided_review_seeks_on_open_and_resume_and_allows_editing(reviewed, app):  # noqa: F811
    project = reviewed.project
    first, second = project.clips
    reviewed._invalidate_review_attestations()
    project.current_time = 3
    reviewed.show()
    reviewed._start_phi_review()
    panel = reviewed._phi_review_panel
    assert project.current_time == first.start_time
    panel.mark_btn.click()
    panel.pause_btn.click()
    assert project.phi_review_progress == {first.id: True}
    project.current_time = 1
    reviewed._start_phi_review()
    panel = reviewed._phi_review_panel
    assert project.current_time == second.start_time
    reviewed.play_button.click()
    assert reviewed._timeline_playing
    reviewed.play_button.click()
    reviewed.timeline.scrub_requested.emit(11)
    reviewed.timeline.scrub_finished.emit(11)
    reviewed.video_view.annotation_added.emit(Annotation(
        id="redact", frame_time=11, ann_duration=1, type="redact", label="", color="#000",
    ))
    app.processEvents()
    assert project.current_time == 11
    assert panel.isVisible() and second.name in panel.item_label.text()
    assert project.phi_review_progress == panel.progress_dict() == {}
    panel.jump_btn.click()
    assert project.current_time == second.start_time
    panel.mark_btn.click()
    assert not project.phi_review_confirmed


def test_pending_timeline_layout_update_is_cancelled_on_delete(app, monkeypatch):  # noqa: F811
    import sys

    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *error: errors.append(error))
    timeline = RichTimelineWidget(ProjectState())
    # A final scrollbar change can queue a resize just before the editor closes.
    timeline.toolbar_scroll.horizontalScrollBar().setRange(0, 100)
    timeline.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()

    assert errors == []


def test_timeline_delete_of_a_label_is_one_undoable_edit_that_resets_review(reviewed):  # noqa: F811
    reviewed.project.annotations.append(
        Annotation(id="note", frame_time=2.0, ann_duration=3.0, type="text", label="Note", color="#fff")
    )
    reviewed.project.selected_annotation_id = "note"
    reviewed._push_history()
    undo_depth = len(reviewed._undo_stack)
    canvas = reviewed.timeline.canvas
    canvas._set_selection(("annotation", "note"))

    canvas._delete_selected_item()

    assert reviewed.project.annotations == []
    assert reviewed.project.selected_annotation_id is None
    assert _review_state(reviewed) == (False, False, False, False, undo_depth + 1, 0)
    reviewed.undo()
    assert [a.id for a in reviewed.project.annotations] == ["note"]


def test_hit_test_does_not_rescan_per_clip_or_annotation(app, monkeypatch):  # noqa: F811
    project = ProjectState()
    project.zoom = 100.0
    project.clips = [
        VideoClip(id=f"c{i}", path="/x.mp4", name="x", duration=300, start_time=i, trim_end=1)
        for i in range(300)
    ]
    project.annotations = [
        Annotation(id=f"a{i}", frame_time=i * 0.5, ann_duration=2.0, type="text", label="n", color="#fff")
        for i in range(200)
    ]
    canvas = TimelineCanvas(project)
    calls = []
    real = editor_panels.project_end_time
    monkeypatch.setattr(editor_panels, "project_end_time", lambda p: calls.append(1) or real(p))

    assert canvas._hit_block(canvas.LABEL_W + 5000.5, 5) is None

    assert len(calls) <= 5, "lane/end-time work must not repeat per annotation"


@pytest.fixture()
def dark_then_light(app):  # noqa: F811
    styles.apply_app_style(app, "light")
    yield
    styles.apply_app_style(app, "light")


def test_tutorial_card_uses_the_current_theme(app, dark_then_light):  # noqa: F811
    parent = QWidget()
    light = TutorialCard(parent).styleSheet()
    styles.apply_app_style(app, "dark")
    dark = TutorialCard(parent).styleSheet()

    assert styles.DARK_THEME.bg_tertiary in dark
    assert styles.LIGHT_THEME.bg_tertiary in light
    assert dark != light


def test_label_presets_follow_a_theme_switch(app, dark_then_light):  # noqa: F811
    panel = LabelsPanel(ProjectState())
    button = panel._builtin_buttons[0][0]
    assert styles.LIGHT_THEME.bg_card in button.styleSheet()

    styles.apply_app_style(app, "dark")
    panel.restyle_presets()

    assert styles.DARK_THEME.bg_card in button.styleSheet()
    assert styles.LIGHT_THEME.bg_card not in button.styleSheet()
    assert styles.DARK_THEME.text_muted in panel._presets_toggle.styleSheet()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_arrowless_timeline_scrollbar_can_drag_and_hides_when_content_fits(app, dark_then_light, theme):  # noqa: F811
    styles.apply_app_style(app, theme)
    project = ProjectState(
        zoom=100,
        clips=[VideoClip(id="clip", path="/tmp/clip.mp4", name="Clip", duration=40, trim_end=40)],
    )
    timeline = RichTimelineWidget(project)
    timeline.setMinimumHeight(340)
    timeline.resize(520, 340)
    timeline.show()
    app.processEvents()
    try:
        bar = timeline.scroll.horizontalScrollBar()
        assert bar.isVisible() and bar.maximum() > 0
        assert timeline.rect().contains(QRect(bar.mapTo(timeline, QPoint()), bar.size()))
        opts = QStyleOptionSlider()
        bar.initStyleOption(opts)
        style = bar.style()
        control = QStyle.ComplexControl.CC_ScrollBar
        assert style.subControlRect(control, opts, QStyle.SubControl.SC_ScrollBarAddLine, bar).isEmpty()
        assert style.subControlRect(control, opts, QStyle.SubControl.SC_ScrollBarSubLine, bar).isEmpty()
        thumb = style.subControlRect(control, opts, QStyle.SubControl.SC_ScrollBarSlider, bar)
        # The thin visible pill leaves a small margin for the pointer.
        assert thumb.height() >= 12
        QTest.mousePress(bar, Qt.MouseButton.LeftButton, pos=thumb.center())
        QTest.mouseMove(bar, thumb.center() + QPoint(46, 0))
        QTest.mouseRelease(bar, Qt.MouseButton.LeftButton, pos=thumb.center() + QPoint(46, 0))
        assert bar.value() > 0

        project.zoom = 1
        timeline.refresh()
        app.processEvents()
        assert bar.maximum() == 0 and not bar.isVisible()
    finally:
        timeline.close()
