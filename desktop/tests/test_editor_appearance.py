"""Regression checks for the editor's transport, status, branding and drawing controls."""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QEnterEvent, QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from neuroedit_desktop.ui import styles
from neuroedit_desktop.ui.branding import ApertureMark, StartupSplash
from test_main_window_headless import app, window  # noqa: F401


def test_transport_shares_timeline_readout(window, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(window, "_sync_player_to_timeline", lambda **kwargs: None)
    window.project.add_clip(tmp_path / "clip.mp4", duration=8, width=640, height=360)
    window.refresh()
    label = window.timeline.time_label
    assert label.parentWidget() is window.play_button.parentWidget()
    window._seek_global(2.5)
    assert label.text() == "0:02.5 / 0:08.0"


def test_preset_outside_palette_clears_previous_swatch(window):  # noqa: F811
    swatch = window._swatch_buttons["#ef4444"]
    swatch.click()
    assert swatch.isChecked()
    window._apply_label_preset("Cranial nerve", "#facc15")
    assert window.swatch_group.checkedButton() is None
    assert "#facc15" in window.color_picker_btn.styleSheet()
    swatch.click()
    assert swatch.isChecked()
    assert window.project.draw_color == "#ef4444"


def test_autosave_tooltip_clears_with_message(window):  # noqa: F811
    window._autosave_completed(window.store, window._autosave_revision)
    status = window.statusBar()
    assert status.currentMessage() == "Autosaved"
    assert status.toolTip() == str(window.store.project_path)
    status.showMessage("Autosave failed")
    assert not status.toolTip()


def test_long_case_name_shows_its_start_and_types_at_its_end(window):  # noqa: F811
    window.project.project_name = "Left MCA aneurysm clipping with bypass, resident teaching version"
    window.resize(window.minimumSize())
    window.show()
    window.activateWindow()
    window.timeline.canvas.setFocus()
    QTest.qWait(30)
    window.refresh()
    name = window.project_name
    assert name.cursorPosition() == 0
    assert name.fontMetrics().horizontalAdvance(name.text()) > name.width()
    assert not name.grab().isNull()
    assert name.text() == name.toolTip() == window.project.project_name
    name.setFocus()
    QTest.keyClicks(name, " 2")
    assert name.text().endswith("version 2")
    name.setSelection(0, 4)
    # What a right-click menu does. Qt sends no editingFinished while it is open.
    name.blockSignals(True)
    for kind in (QEvent.Type.FocusOut, QEvent.Type.FocusIn):
        QApplication.sendEvent(name, QFocusEvent(kind, Qt.FocusReason.PopupFocusReason))
    assert name.selectedText() == "Left"


def test_narrow_transport_keeps_actions_and_restores_title(window):  # noqa: F811
    window.resize(window.minimumSize())
    window.show()
    timeline = window.timeline
    for width, compact in [(window.minimumWidth(), True), (1440, False), (window.minimumWidth(), True)]:
        window.resize(width, 700)
        QApplication.processEvents()
        assert timeline.toolbar_title.isHidden() == compact
        assert all(b.isVisible() for b in (timeline.marker_btn, timeline.cut_btn, timeline.fades_btn))


def test_seeking_highlights_the_current_clip_in_the_media_list(window, tmp_path, monkeypatch):  # noqa: F811
    clips = [window.project.add_clip(tmp_path / f"{n}.mp4", duration=4, width=64, height=36) for n in "ab"]
    window.refresh()

    def sync(**_kwargs):
        window.project.active_clip_id = window._clip_at_time(window.project.current_time).id

    monkeypatch.setattr(window, "_sync_player_to_timeline", sync)
    for time_s, clip in ((5, clips[1]), (1, clips[0])):
        window._seek_global(time_s)
        assert window.media_panel._selected_clip_id() == clip.id


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_current_clip_has_a_solid_title_bar(window, app, tmp_path, monkeypatch, theme):  # noqa: F811
    monkeypatch.setattr(window, "_sync_player_to_timeline", lambda **_kwargs: None)
    current, other = (
        window.project.add_clip(tmp_path / f"{n}.mp4", duration=4, width=64, height=36) for n in "ab"
    )
    window.project.active_clip_id = current.id
    window.show()
    try:
        window._apply_theme_mode(theme)
        canvas = window.timeline.canvas
        image = canvas.grab().toImage()
        scale = image.devicePixelRatio()

        def title_bar(clip):
            rect = canvas._block_rect(clip.start_time, clip.display_duration, 0, window.project.zoom)
            point = QPoint(round(rect.center().x()), round(rect.top()) + 5)
            return image.pixelColor(round(point.x() * scale), round(point.y() * scale))

        primary = QColor(styles.THEMES[theme].primary)
        assert title_bar(current) == primary
        assert title_bar(other) != primary
    finally:
        window._apply_theme_mode("light")


def test_export_card_stays_in_the_window_and_waits_while_hovered(window, tmp_path):  # noqa: F811
    output = tmp_path / ("A very long exported teaching case name " * 4 + ".mp4")
    output.write_bytes(b"x" * 2048)
    window.show()
    focused = QApplication.focusWidget()
    window._show_export_toast(output, ["Skipped a missing track"])
    card = window._export_toast
    assert QApplication.focusWidget() is focused
    assert card.label.toolTip() == output.name and "…" in card.label.text()
    assert "2 KB" in card.detail.text() and "1 note" in card.detail.text()
    for size in (window.minimumSize(), window.minimumSize() * 1.4):
        window.resize(size)
        QApplication.processEvents()
        assert window.rect().contains(card.geometry())
    center = QPointF(card.rect().center())
    QApplication.sendEvent(card, QEnterEvent(center, center, center))
    assert not card._timer.isActive()
    QApplication.sendEvent(card, QEvent(QEvent.Type.Leave))
    assert card._timer.isActive()
    card.dismissed.emit()
    assert window._export_toast is None


def test_aperture_ends_on_the_exact_logo_and_splash_leaves(app, monkeypatch):  # noqa: F811
    mark = ApertureMark(64, "light")
    finished = mark.grab().toImage()
    mark.set_openness(0.2)
    assert mark.grab().toImage() != finished
    monkeypatch.setattr(styles, "motion_enabled", lambda _widget: False)
    mark.open()
    assert mark.grab().toImage() == finished

    splash = StartupSplash("dark")
    assert splash.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    splash.show()
    splash.advance(0.5)
    splash.finish()
    assert not splash.isVisible()


def test_drop_prompt_answers_a_drag(window):  # noqa: F811
    view = window.video_view
    view.set_drop_active(True)
    assert view._drop_title.text() == "Release to add"
    view.set_drop_active(False)
    assert view._drop_title.text() == "Drop video or images here"
