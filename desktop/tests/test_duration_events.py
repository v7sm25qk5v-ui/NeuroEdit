"""NE-019: media duration events do not dirty an unchanged project, and a no-op
history push does not drop the redo stack."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_main_window_headless import app, reviewed, window  # noqa: F401


def test_unchanged_duration_event_keeps_project_clean(reviewed):  # noqa: F811
    win = reviewed
    refreshes = []
    win.refresh = lambda *a, **k: refreshes.append(1)
    before = (len(win._undo_stack), len(win._redo_stack))

    win._duration_changed(10000)

    assert win.dirty is False
    assert refreshes == []
    assert (len(win._undo_stack), len(win._redo_stack)) == before


def test_zero_or_negative_duration_event_is_ignored(reviewed):  # noqa: F811
    reviewed._duration_changed(0)
    reviewed._duration_changed(-5)
    assert reviewed.dirty is False


def test_corrected_duration_is_saved_without_history_or_redo_loss(reviewed):  # noqa: F811
    win = reviewed
    before = (len(win._undo_stack), len(win._redo_stack))

    win._duration_changed(12500)

    clip = win.project.clips[0]
    assert clip.duration == 12.5
    assert clip.trim_end == 12.5
    assert win.dirty is True
    assert (len(win._undo_stack), len(win._redo_stack)) == before


def test_noop_push_history_keeps_redo(reviewed):  # noqa: F811
    win = reviewed
    assert len(win._redo_stack) == 1
    win._push_history()  # nothing changed since the undo
    assert len(win._redo_stack) == 1
    assert win.redo_action.isEnabled()


def test_real_change_push_history_clears_redo(reviewed):  # noqa: F811
    win = reviewed
    win.project.project_name = "something new"
    win._push_history()
    assert win._redo_stack == []
    assert not win.redo_action.isEnabled()


def test_undo_redo_across_source_change_survives_duration_events(reviewed):  # noqa: F811
    win = reviewed
    win.redo()
    win._duration_changed(10000)  # Qt re-emits after the source reloads
    win.undo()
    win._duration_changed(10000)
    assert len(win._redo_stack) == 1
    win.redo()
    assert win.project.project_name == "renamed"


def test_player_reload_preserves_a_single_trimmed_frame_and_manual_gap(reviewed):  # noqa: F811
    first, second = reviewed.project.clips
    first.trim_end -= 1 / 60
    second.start_time = 13
    reviewed._duration_changed(10000)
    assert first.trim_end == 10 - 1 / 60
    assert second.start_time == 13
    assert not reviewed.dirty


def test_audio_tail_does_not_extend_probed_video_or_move_the_next_cut(reviewed):  # noqa: F811
    from neuroedit_desktop.video_probe import VideoProbe

    first, second = reviewed.project.clips
    signature = ("video", first.path, 0, 42)
    reviewed._media_stat_cache[signature[:2]] = (0, signature)
    reviewed._media_problem_cache[signature] = VideoProbe(240, 100, 100, 24)
    reviewed._duration_changed(10100)
    assert first.duration == first.trim_end == second.start_time == 10
    assert not reviewed.dirty and reviewed.project.phi_review_confirmed


def test_duration_correction_moves_redactions_with_cut_and_requires_review(reviewed):  # noqa: F811
    from neuroedit_desktop.models import Annotation

    first, second = reviewed.project.clips
    second.start_time = 12
    mask = Annotation("mask", 13, 1, "redact", "", "#000000")
    reviewed.project.annotations.append(mask)
    reviewed._duration_changed(12500)
    assert second.start_time == 14.5 and mask.frame_time == 15.5
    assert not reviewed.project.phi_review_confirmed
