"""A synthetic teaching case through import, review, reopen and actual MP4 export."""
from __future__ import annotations

import subprocess

import cv2

from neuroedit_desktop.exporter import ProjectExporter, require_ffmpeg
from neuroedit_desktop.models import Annotation
from neuroedit_desktop.ui.dialogs import ExportDialog, ExportHistoryDialog
from neuroedit_desktop.ui.main_window import MainWindow
from test_export_sheet import _pump
from test_main_window_headless import _wait_for_import, app, window  # noqa: F401


def test_teaching_case(window, tmp_path, monkeypatch, writable_export_folder):  # noqa: F811
    # A distinct colour on each side of the cut exposes a repeated or misplaced clip.
    source = tmp_path / "recording.mp4"
    subprocess.run([
        require_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
        "color=white:s=320x180:r=24:d=0.5[a];color=yellow:s=320x180:r=24:d=0.5[b];"
        "[a][b]concat=n=2:v=1:a=0",
        "-c:v", "libx264", str(source),
    ], check=True, timeout=20)
    window.show()
    window._import_media_files([source])
    _wait_for_import(window)
    window._seek_global(0.5)
    window.split_clip_action.trigger()
    assert len(window.project.clips) == 2
    window.video_view.annotation_added.emit(Annotation(
        "a", 0, 0, "rect", "Landmark", "#ff0000", opacity=1,
        geometry={"x": 0.6, "y": 0.5, "width": 0.2, "height": 0.3, "width_px": 6},
    ))
    window.video_view.annotation_added.emit(Annotation(
        "b", 0.25, 0.5, "redact", "", "#000000",
        geometry={"x": 0.1, "y": 0.1, "width": 0.3, "height": 0.25},
    ))
    window.phi_review_action.trigger()
    assert window._phi_review_panel.isVisible()
    for start in (0, 0.5):
        assert window.project.current_time == start
        window._phi_review_panel.mark_btn.click()
    assert window.project.phi_review_confirmed
    case = tmp_path / "Teaching case"
    monkeypatch.setattr(window, "_ask_save_destination", lambda: case)
    window._save_project_as()
    assert window.close()

    def confirm_export(sheet):
        assert sheet.phi_check.isChecked() and not sheet.export_button.isEnabled()
        sheet.name_edit.setText("Teaching")
        sheet.preset_buttons["720p"].setChecked(True)
        sheet.deid_check.setChecked(True)
        sheet.consent_check.setChecked(True)
        assert sheet.export_button.isEnabled()
        sheet.export_button.click()
        return sheet.result()

    monkeypatch.setattr(ExportDialog, "exec", confirm_export)
    monkeypatch.setattr(ProjectExporter, "_has_encoder", lambda *_: False)  # software on every host
    errors = []
    reopened = MainWindow()
    monkeypatch.setattr(reopened, "_show_export_failure", lambda *args: errors.append(args))
    try:
        reopened._open_recent_project(str(case / "project.json"))
        _pump(lambda: reopened._startup_media_timer is None)
        assert [clip.trim_start for clip in reopened.project.clips] == [0, 0.5]
        assert reopened.project.annotations[0].label == "Landmark"
        reopened._export_project()
        _pump(lambda: reopened._export_thread is None, timeout=20)
        assert not errors
        reopened._export_toast.review_button.click()
        from neuroedit_desktop.ui.export_review import ExportReviewDialog

        review = reopened.findChild(ExportReviewDialog)
        assert review.player.source().toLocalFile() == str(tmp_path / "Teaching.mp4")
        _pump(lambda: review.player.videoSink().videoFrame().isValid())
        assert review.player.hasVideo() and not review.player.isPlaying()
        assert "No audio" in review.hint.text()
        review.seek.setValue(500)
        _pump(lambda: review.player.position() >= 490)
        review.reject()
        assert review.player.source().isEmpty()
        assert reopened.project.phi_review_confirmed
        reopened._show_export_history()
        history = reopened.findChild(ExportHistoryDialog)
        assert history.review_btn.isEnabled()
        history.review_btn.click()
        assert history.findChild(ExportReviewDialog).isVisible()
        history.findChild(ExportReviewDialog).reject()
        history.reject()
    finally:
        reopened.close()
        reopened.deleteLater()

    report = case / "Export Reports" / "Teaching.export-report.txt"
    assert "PHI review completed: True" in report.read_text(encoding="utf-8")
    movie = cv2.VideoCapture(str(tmp_path / "Teaching.mp4"))
    try:
        assert movie.get(cv2.CAP_PROP_FPS) == 24
        for index in range(24):
            ok, frame = movie.read()
            assert ok, index
            assert frame.shape[:2] == (720, 1280)
            blue, green, red = frame[600, 100]  # uncovered source is white, then yellow
            assert red > 230 and green > 230, index
            assert (blue > 230 if index < 12 else blue < 20), index
            blue, green, red = frame[360, 895]  # landmark outline
            assert red > 230 and green < 20 and blue < 20, index
            banner = frame[100:220, 160:480]
            if 6 <= index <= 18:  # redaction spans both sides of the cut, inclusive
                assert banner.max() < 10, index
            else:
                assert banner[:, :, 1].min() > 235, index
        assert not movie.read()[0]
    finally:
        movie.release()
