"""Surgeon-facing review controls must never change the exported sequence."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from neuroedit_desktop.ui.dialogs import PhiReviewDialog
from test_main_window_headless import app, window  # noqa: F401
from test_phi_review import _project_with_media


def test_preview_rate_does_not_change_the_edit_or_consume_undo(window, tmp_path):  # noqa: F811
    clip = window.project.add_clip(tmp_path / "case.mp4", duration=6, width=200, height=100)
    clip.speed = 0.5
    window.project.phi_review_confirmed = True
    window._seed_history()
    window.show()
    window.activateWindow()
    window.timeline.canvas.setFocus()
    QTest.qWait(30)
    menu = window.speed_btn.menu()
    next(a for a in menu.actions() if a.text() == "4×").trigger()
    assert window.project.playback_rate == 4 and window.player.playbackRate() == 2
    QTest.keyClick(window.timeline.canvas, Qt.Key.Key_Period)
    assert window.project.playback_rate == 4
    QTest.keyClick(window.timeline.canvas, Qt.Key.Key_Comma)
    assert window.project.playback_rate == 2
    QTest.keyClick(window.timeline.canvas, Qt.Key.Key_Slash)
    assert window.project.playback_rate == 1 and window.player.playbackRate() == 0.5
    window.project_name.setFocus()
    QTest.keyClicks(window.project_name, ".,/")
    assert window.project_name.text().endswith(".,/")
    assert window.project.phi_review_confirmed and clip.speed == 0.5
    assert len(window._undo_stack) == 1


def test_review_returns_to_skipped_sections_and_counts_only_pending_items(app):  # noqa: F811
    project = _project_with_media()
    dialog = PhiReviewDialog(project)
    seeks = []
    dialog.seek_requested.connect(seeks.append)
    dialog.skip_btn.click()
    assert dialog.progress.value() == 0 and dialog.progress.maximum() == 3
    dialog.mark_btn.click()
    dialog.mark_btn.click()
    assert dialog._index == 0 and seeks[-1] == 0
    assert "1 left" in dialog.progress_label.text()
    assert dialog.progress.value() == 2
    assert not dialog.result()
    dialog.mark_btn.click()
    assert dialog.result() == dialog.DialogCode.Accepted
    assert dialog.progress.value() == 3
    assert len(dialog.progress_dict()) == 3
