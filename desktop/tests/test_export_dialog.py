"""Export preset recommendation: source-resolution + intended-use driven
default, with the dialog preselecting it."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from neuroedit_desktop.models import ProjectState, VideoClip, new_id  # noqa: E402
from neuroedit_desktop.ui.main_window import (  # noqa: E402
    ExportDialog,
    recommended_preset_key,
)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _project(height: int | None = None, goal: str = "talk-adjunct") -> ProjectState:
    project = ProjectState()
    project.video_goal = goal
    if height is not None:
        width = {720: 1280, 1080: 1920, 2160: 3840}.get(height, 1920)
        project.clips.append(
            VideoClip(id=new_id(), path="/tmp/a.mp4", name="A", duration=10.0,
                      start_time=0.0, trim_start=0.0, trim_end=10.0,
                      width=width, height=height)
        )
    return project


def test_no_clips_recommends_1080p():
    key, _reason = recommended_preset_key(_project())
    assert key == "1080p"
    assert recommended_preset_key(None)[0] == "1080p"


def test_sub_1080_source_recommends_720p_not_upscale():
    key, reason = recommended_preset_key(_project(height=720))
    assert key == "720p"
    assert "upscal" in reason


def test_4k_source_big_screen_goal_recommends_4k():
    assert recommended_preset_key(_project(height=2160, goal="conference"))[0] == "4k"
    assert (
        recommended_preset_key(_project(height=2160, goal="standalone-publication"))[0]
        == "4k"
    )


def test_4k_source_talk_adjunct_stays_1080p():
    assert recommended_preset_key(_project(height=2160, goal="talk-adjunct"))[0] == "1080p"


def test_dialog_preselects_recommendation(app):
    dialog = ExportDialog(_project(height=720))
    assert dialog.selected_preset().key == "720p"
    assert dialog.preset_buttons["720p"].isChecked()
    assert "Recommended for this project" in dialog.help_label.text()
    settings = dialog.export_settings(Path("/tmp/x.mp4"))
    assert (settings.width, settings.height) == (1280, 720)


def test_dialog_defaults_keep_simple_path(app):
    dialog = ExportDialog(_project(height=1080))
    assert dialog.selected_preset().key == "1080p"
    assert not dialog.more_widget.isVisibleTo(dialog)  # more options stay collapsed
    assert dialog.mute_source_audio_check.isChecked()  # privacy default intact


def test_privacy_guidance_fits_dialog(app):
    dialog = ExportDialog(_project(height=1080))
    dialog.show()
    app.processEvents()
    check = dialog.mute_source_audio_check
    guidance = next(label for label in dialog.findChildren(QLabel)
                    if label.text().startswith("Original audio may contain spoken PHI."))
    assert check.isChecked()
    assert check.width() >= check.sizeHint().width()
    assert guidance.wordWrap()
    assert guidance.height() >= guidance.heightForWidth(guidance.width())
    dialog.close()


def test_short_export_sheet_keeps_actions_visible_and_checks_reachable(app):
    dialog = ExportDialog(_project(height=1080))
    dialog.show()
    dialog.more_toggle.click()
    dialog.resize(dialog.minimumWidth(), 425)
    app.processEvents()
    assert dialog.scroll.verticalScrollBar().maximum() > 0
    assert dialog.scroll.horizontalScrollBar().maximum() == 0
    dialog.deid_check.setFocus()
    QTest.keyClick(dialog.deid_check, Qt.Key.Key_Tab)
    app.processEvents()
    assert not dialog.consent_check.visibleRegion().isEmpty()
    assert dialog.rect().contains(dialog.buttons.geometry())
    assert not dialog.export_button.isEnabled()
    dialog.close()
