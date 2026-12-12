"""Compare decoded pixels across real VFR edits, scrub previews and masks."""
from __future__ import annotations

import subprocess
from threading import Event
from time import monotonic, sleep

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from neuroedit_desktop.exporter import ExportSettings, ProjectExporter, require_ffmpeg
from neuroedit_desktop.models import Annotation, ProjectState
from neuroedit_desktop.sam_backend import SamBackend
from neuroedit_desktop.ui.scrub_preview import ScrubDecoder, ScrubTarget
from neuroedit_desktop.ui.timeline_thumbnails import _decode_thumbnails


@pytest.fixture(scope="module")
def recording(tmp_path_factory):
    path = tmp_path_factory.mktemp("variable") / "source.mp4"
    # The first 2 seconds are white at 10 fps, the next 2 yellow at 60 fps.
    subprocess.run([
        require_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
        "color=white:s=128x96:r=60:d=2[a];color=yellow:s=128x96:r=60:d=2[b];"
        "[a][b]concat=n=2:v=1:a=0",
        "-vf", "select='not(mod(n,6))+gte(n,120)'", "-fps_mode", "vfr",
        "-c:v", "libx264", "-g", "40", str(path),
    ], check=True, timeout=20)
    return path


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_mixed_speed_export_preserves_every_cut_and_redaction(app, recording, tmp_path):
    project = ProjectState()
    # 1.5s slow white, 0.75s fast yellow, then back to the earlier white section.
    for start, end, speed in [(1.25, 2, 0.5), (2, 3.5, 2), (0.5, 1.5, 1)]:
        clip = project.add_clip(recording, 4, 128, 96)
        clip.trim_start, clip.trim_end, clip.speed = start, end, speed
    project.annotations = [
        Annotation("box", 0, 0, "rect", "", "#ff0000", opacity=1,
                   geometry={"x": 0.5, "y": 0.5, "width": 0.3, "height": 0.3, "width_px": 8}),
        Annotation("banner", 1.25, 1.25, "redact", "", "#000000",
                   geometry={"x": 0, "y": 0, "width": 0.4, "height": 0.4}),
    ]
    out = tmp_path / "mixed.mp4"
    exporter = ProjectExporter(project, ExportSettings(out, 128, 96, 24, 20, "test"))
    exporter._software_encoder_only = True
    exporter.export()
    cap = cv2.VideoCapture(str(out))
    try:
        for index in range(78):
            ok, frame = cap.read()
            assert ok, index
            assert (frame[80, 12, 0] < 15 if 36 <= index < 54 else frame[80, 12, 0] > 230), index
            blue, green, red = frame[48, 84]
            assert red > 220 and blue < 25 and green < 25, index
            # Frame 61 still displays the protected source frame at 0.7s
            # (timeline 2.45s), even though the output clock has passed 2.5s.
            if 30 <= index <= 61:
                assert frame[8:32, 8:40].max() < 15, index
            else:
                assert frame[8:32, 8:40, 1].min() > 230, index
        assert not cap.read()[0]
    finally:
        cap.release()


def test_thumbnails_sample_vfr_presentation_times(recording):
    frames = _decode_thumbnails(str(recording), [1000, 1250, 2100], Event())
    assert frames[1000].pixelColor(10, 10).blue() > 230
    assert frames[1250].pixelColor(10, 10).blue() > 230
    assert frames[2100].pixelColor(10, 10).blue() < 15


def test_scrub_forwards_and_backwards_uses_displayed_frame(app, recording):
    decoder = ScrubDecoder()
    try:
        for ms, expected in [(1000, 1000), (1250, 1200), (2100, 2100), (750, 700)]:
            decoder.request(ScrubTarget("a", str(recording), 0, 0, 4, ms))
            deadline = monotonic() + 3
            while (frame := decoder.take()) is None:
                assert monotonic() < deadline
                sleep(0.005)
            assert frame.source_ms == pytest.approx(expected)
            assert frame.image.pixelColor(10, 10).blue() == pytest.approx(255 if ms < 2000 else 0, abs=8)
    finally:
        decoder.close()


def test_sam_seed_and_window_use_matching_timestamps(recording):
    backend = SamBackend()
    seed = backend._grab_frame(recording, 1.0)
    assert seed[24, 24, 2] > 230
    frames, times, _ = backend._load_video_window(recording, 1.0, 0.25)
    assert times == pytest.approx([1.0, 1.1, 1.2])
    assert np.array_equal(frames[0], seed)


@pytest.mark.parametrize("annotated", [False, True])
def test_untrimmed_variable_rate_export_uses_video_end_time(app, recording, tmp_path, annotated):
    from neuroedit_desktop.video_probe import probe_video

    probe = probe_video(recording)
    assert probe.duration == pytest.approx(4.0)
    project = ProjectState()
    project.add_clip(recording, probe.duration, probe.width, probe.height)
    if annotated:
        project.annotations.append(Annotation(
            "banner", 0, 0, "redact", "", "#000000",
            geometry={"x": 0, "y": 0, "width": 0.4, "height": 0.4},
        ))
    output = tmp_path / "complete.mp4"
    exporter = ProjectExporter(project, ExportSettings(output, 128, 96, 30, 20, "test"))
    exporter._software_encoder_only = True
    exporter.export()
    assert probe_video(output).frame_count == 120


def test_vfr_backward_seek_near_sparse_end(app, tmp_path):
    from neuroedit_desktop.video_probe import probe_video

    path = tmp_path / "slow_end.mp4"
    subprocess.run([
        require_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=64x64:r=60:d=4",
        "-vf", "select='not(mod(n,6))+lt(n,120)'", "-fps_mode", "vfr",
        "-c:v", "libx264", "-g", "40", str(path),
    ], check=True, timeout=20)
    probe = probe_video(path)
    assert probe.duration > 3.9
    project = ProjectState()
    clip = project.add_clip(path, probe.duration, 64, 64)
    exporter = ProjectExporter(project, ExportSettings(tmp_path / "out.mp4", 64, 64, 30, 20, "test"))
    try:
        for target, expected in [(3.9, 3.9), (3.25, 3.2), (1.0, 1.0)]:
            assert exporter._frame_for_clip(clip, target) is not None
            assert exporter._video_states[clip.path].source_s == pytest.approx(expected)
    finally:
        exporter._release_captures()
