"""Exercise the same workspace controls used to prepare a teaching case."""
import pytest
from PySide6.QtWidgets import QScrollArea

from neuroedit_desktop.models import AudioTrack, ProjectState, Slide
from test_main_window_headless import app, window  # noqa: F401


@pytest.mark.parametrize("width", [1100, 1440])
def test_footage_first_workspace(window, app, width):  # noqa: F811
    window.resize(width, 780)
    window.show()
    app.processEvents()
    assert window.panel_scroll.isHidden()
    wide = window.video_view.width()
    window.panel_buttons["tips"].click()
    app.processEvents()
    assert window.tips_panel.isVisible()
    assert window.tips_panel.video_type.currentData() == "educational"
    assert window.video_view.width() < wide
    window.panel_buttons["edit"].click()
    app.processEvents()
    assert window.video_view.width() == wide
    for tool in ("select", "arrow", "redact"):
        window.tool_buttons[tool].click()
        app.processEvents()
        assert window.findChild(QScrollArea, "headerScroll").horizontalScrollBar().maximum() == 0
    assert not window.undo_action.isEnabled()
    assert ProjectState.from_dict(window.project.to_dict()).active_panel == "edit"


def test_case_plan_video_type_is_undoable(window):  # noqa: F811
    window.panel_buttons["tips"].click()
    combo = window.tips_panel.video_type
    combo.setCurrentIndex(combo.findData("conference"))
    combo.activated.emit(combo.currentIndex())
    assert window.project.video_type == "conference"
    window.undo()
    assert window.project.video_type == combo.currentData() == "educational"


def test_case_notes_cannot_restore_review_after_a_timeline_edit(window):  # noqa: F811
    window.panel_buttons["tips"].click()
    plan = window.tips_panel
    plan.phi_check.setChecked(True)
    plan.deid_check.setChecked(True)
    assert window.project.phi_review_confirmed and window.project.deidentified_confirmed
    window.timeline.project_changed.emit()
    assert not window.project.phi_review_confirmed
    plan.story_fields["storyboard_objective"].setPlainText("Identify the landmark")
    assert not window.project.phi_review_confirmed and not window.project.deidentified_confirmed
    assert not plan.phi_check.isChecked() and not plan.deid_check.isChecked()


def test_edit_workspace_exposes_only_relevant_drawing_options(window):  # noqa: F811
    window.show()
    assert window.tool_buttons["redact"].text() == "Redact"
    assert not window.width_slider.isVisible()
    window.tool_buttons["arrow"].click()
    assert window.width_slider.isVisible() and window.label_input.isVisible()
    window.tool_buttons["redact"].click()
    assert not window.width_slider.isVisible() and not window.label_input.isVisible()
    assert "entire" in window.tool_hint.text().lower()
    window.review_btn.click()
    assert window._phi_review_panel.isVisible()
    window._phi_review_panel.pause_btn.click()
    assert window.media_panel.isVisible()


def test_timeline_activation_reveals_matching_inspector(window, tmp_path):  # noqa: F811
    window.project.slides.append(Slide("slide", "Teaching point"))
    window.project.audio_tracks.append(AudioTrack("track", str(tmp_path / "take.wav"), "Take"))
    window.refresh()
    window.show()
    window._timeline_item_activated("slide", "slide")
    assert window.slides_panel.isVisible()
    window._timeline_item_activated("audio", "track")
    assert window.audio_panel.isVisible()
