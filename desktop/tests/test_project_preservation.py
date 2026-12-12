# ruff: noqa: F811
"""Opening, copying and closing a project must preserve the original files."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from neuroedit_desktop import project_copy
from neuroedit_desktop.models import SCHEMA_VERSION, Annotation, AudioTrack, ProjectState, Slide
from neuroedit_desktop.project_store import ProjectStore
from neuroedit_desktop.ui import main_window as mw
from test_main_window_headless import app, make_window_with_autosave, window  # noqa: F401


def _open(window, monkeypatch, path):
    monkeypatch.setattr(mw.QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    monkeypatch.setattr(window, "_start_restored_media_check", lambda *a: None)
    monkeypatch.setattr(window, "_add_to_recent", lambda *a: None)
    monkeypatch.setattr(window, "_sync_player_to_timeline", lambda **k: None)
    monkeypatch.setattr(window, "_load_active_clip", lambda: None)
    window._open_project()


def _contents(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("copy", [False, True])
@pytest.mark.parametrize("legacy", [False, True])
def test_moved_project_uses_own_masks_narration_and_stills(window, tmp_path, monkeypatch, copy, legacy):
    source = tmp_path / "source"
    store = ProjectStore.create(source)
    assets = ["masks/static.png", "masks/first.png", "masks/last.png", "audio/take.wav", "stills/slide.png"]
    for name in assets:
        (source / name).write_bytes(name.encode())
    static, first, last, audio, slide = [str(source / name) for name in assets]
    project = ProjectState(
        annotations=[
            Annotation("a", 0, 1, "mask", "Static", "#fff", mask_path=static),
            Annotation("b", 0, 1, "tracked-mask", "Track", "#fff", mask_frames=[
                {"time": 0, "mask_path": first}, {"time": 0.5, "mask_path": last},
            ]),
        ],
        audio_tracks=[AudioTrack(id="a", path=audio, name="Voice")],
        slides=[Slide("s", "Still", image_path=slide)],
    )
    external = tmp_path / "external" / "media" / "footage.mp4"
    external.parent.mkdir(parents=True)
    external.write_bytes(b"linked")
    project.add_clip(external, duration=1, width=100, height=100)
    (source / "media").mkdir()
    (source / "media" / external.name).write_bytes(b"unrelated")
    if legacy:
        store.project_path.write_text(json.dumps(project.to_dict()))
    else:
        store.save(project)
    before = _contents(source)
    moved = tmp_path / "moved"
    if copy:
        shutil.copytree(source, moved)
    else:
        source.rename(moved)
    _open(window, monkeypatch, moved / "project.json")
    window.close()
    _, reopened = ProjectStore.open(moved / "project.json")
    for loaded in (window.project, reopened):
        paths = [loaded.annotations[0].mask_path]
        paths.extend(frame["mask_path"] for frame in loaded.annotations[1].mask_frames)
        paths.extend([loaded.audio_tracks[0].path, loaded.slides[0].image_path])
        assert paths == [str(moved / name) for name in assets]
        assert loaded.clips[0].path == str(external)
    assert _contents(moved) == before
    if copy:
        assert _contents(source) == before


@pytest.mark.parametrize("outcome", ["cancel", "manifest_error", "success"])
def test_save_as_existing_project_preserves_assets(window, tmp_path, monkeypatch, outcome):
    folder = tmp_path / "existing"
    store = ProjectStore.create(folder)
    prior = ProjectState()
    for name in ("first.wav", "second.wav"):
        original = folder / "audio" / name
        original.write_bytes(b"old")
        incoming = window.store.project_path.parent / "audio" / name
        incoming.write_bytes(b"new")
        prior.audio_tracks.append(AudioTrack(name, str(original), name))
        window.project.audio_tracks.append(AudioTrack(name, str(incoming), name))
    store.save(prior)
    before = _contents(folder)
    window._mark_dirty()
    window.project.project_name = "Next"
    window._mark_dirty()
    monkeypatch.setattr(window, "_ask_save_destination", lambda: folder)
    monkeypatch.setattr(window, "_add_to_recent", lambda *a: None)
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *a: mw.QMessageBox.StandardButton.Yes)
    if outcome == "cancel":
        copy_files = project_copy.copy_files
        monkeypatch.setattr(project_copy, "copy_files", lambda jobs, progress, cancel:
                            copy_files(jobs, progress, lambda: progress.index == 2))
    elif outcome == "manifest_error":
        def fail_save(self, project):
            if self.project_path == store.project_path:
                raise OSError("Manifest failed")
            self.save_data(project.to_dict())
        monkeypatch.setattr(ProjectStore, "save", fail_save)
        monkeypatch.setattr(mw.QMessageBox, "critical", lambda *a: None)
    window._save_project_as()
    if outcome == "success":
        _, saved = ProjectStore.open(store.project_path)
        assert all(Path(t.path).parent == folder / "audio" for t in saved.audio_tracks)
        assert [Path(t.path).read_bytes() for t in saved.audio_tracks] == [b"new", b"new"]
        window.undo()
        assert [t.path for t in window.project.audio_tracks] == [t.path for t in saved.audio_tracks]
    else:
        assert window.store.project_path != store.project_path
        assert _contents(folder) == before


@pytest.mark.parametrize("compatible_copy", [False, True])
def test_newer_project_survives_inspection_save_and_close(window, tmp_path, monkeypatch, compatible_copy):
    folder = tmp_path / "future"
    store = ProjectStore.create(folder)
    (folder / "masks" / "future.png").write_bytes(b"unknown asset")
    project = ProjectState()
    project.add_clip(tmp_path / "linked.mp4", duration=1, width=100, height=100)
    data = project.to_dict()
    data["clips"][0]["future_setting"] = True
    data.update(schema_version=SCHEMA_VERSION + 1, unknown_field=True)
    store.project_path.write_text(json.dumps(data))
    before = _contents(folder)
    monkeypatch.setattr(mw.QMessageBox, "warning", lambda *a: None)
    _open(window, monkeypatch, store.project_path)
    assert window.store.is_read_only and not window.import_video_action.isEnabled()
    with pytest.raises(PermissionError):
        window.store.save(window.project)
    window._set_panel("tips")
    window._autosave()
    assert not window.dirty
    destination = tmp_path / "compatible" if compatible_copy else folder
    monkeypatch.setattr(window, "_ask_save_destination", lambda: destination)
    window._save_project()
    if compatible_copy:
        assert window.store.project_path == destination / "project.json"
        assert not window.store.is_read_only and window.import_video_action.isEnabled()
        assert window.project.loaded_schema_version <= SCHEMA_VERSION
    window.close()
    assert _contents(folder) == before


def test_incompatible_future_autosave_stays_in_place(make_window_with_autosave):
    raw = json.dumps({"schema_version": SCHEMA_VERSION + 1, "clips": 42}).encode()
    warnings = []
    win = make_window_with_autosave(raw, warnings)
    assert win.store.is_read_only and not win.save_as_action.isEnabled()
    assert warnings[0][0] == "Cannot read newer project"
    win._new_project()
    win.close()
    assert win.store.project_path.read_bytes() == raw


def test_storage_migration_rebases_live_and_undo_assets(window, tmp_path, monkeypatch):
    old = window.store.project_path.parent
    new = tmp_path / "new"
    take = old / "audio" / "recording.wav"
    take.write_bytes(b"recording")
    window.project.audio_tracks.append(AudioTrack("voice", str(take), "Voice"))
    window._mark_dirty()
    window.project.project_name = "Edited"
    window._mark_dirty()
    monkeypatch.setattr(mw.QMessageBox, "question", lambda *a: mw.QMessageBox.StandardButton.Yes)
    window._offer_storage_migration(old, new)
    assert window.dirty
    window._autosave()
    _, saved = ProjectStore.open(new / "project.json")
    expected = new / "audio" / take.name
    assert Path(saved.audio_tracks[0].path) == expected
    window.undo()
    assert Path(window.project.audio_tracks[0].path) == expected
    assert take.read_bytes() == expected.read_bytes()


def test_missing_tracked_frame_suppresses_cleanup(window):
    masks = window.store.project_path.parent / "masks"
    candidate = masks / "recoverable.png"
    candidate.write_bytes(b"keep")
    window.project.annotations.append(Annotation(
        "b", 0, 1, "tracked-mask", "Track", "#fff",
        mask_frames=[{"time": 0, "mask_path": str(masks / "missing.png")}],
    ))
    window._cleanup_orphan_masks()
    assert candidate.read_bytes() == b"keep"
