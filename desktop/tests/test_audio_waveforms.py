"""Live narration changes must refresh the real timeline waveform."""
import struct
import wave

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from neuroedit_desktop.models import AudioTrack, ProjectState
from neuroedit_desktop.ui import audio_waveforms
from neuroedit_desktop.ui.editor_panels import RichTimelineWidget


def test_trim_excludes_samples_after_end_and_leaves_silent_tail(tmp_path):
    source = tmp_path / "narration.wav"
    with wave.open(str(source), "wb") as out:
        out.setparams((1, 2, 48000, 0, "NONE", ""))
        # Silence for 15 ms followed by a 10 ms tone, across two 10 ms bins.
        out.writeframes(bytes(2 * 720) + struct.pack("<h", 30000) * 480)
    peaks = audio_waveforms._peaks(str(source), 0.05)
    assert len(peaks) == 5
    assert peaks[0] == 0 and peaks[1] > 0 and peaks[2] > 0
    assert peaks[3:] == (0, 0)
    assert audio_waveforms._peaks(str(source), 0.015) == (0, 0)


def test_live_audio_import_edits_and_removal(monkeypatch):
    app = QApplication.instance() or QApplication([])
    project = ProjectState()
    timeline = RichTimelineWidget(project)
    waveforms = timeline.canvas._waveforms
    calls = []

    def peaks(path, duration):
        calls.append((path, duration))
        return (duration,)

    monkeypatch.setattr(audio_waveforms, "_peaks", peaks)
    try:
        track = AudioTrack("voice", "voice.wav", "Narration", duration=2)
        project.audio_tracks.append(track)
        timeline.refresh()
        assert waveforms._timer.isActive()

        def wait_for_update():
            for _ in range(100):
                if not waveforms._timer.isActive():
                    return
                QTest.qWait(10)
            pytest.fail("waveform update did not settle")

        wait_for_update()
        assert waveforms._data[(track.path, 2)] == (2,)
        track.start_time = 3
        timeline.refresh()
        assert not waveforms._timer.isActive()
        track.duration = 1
        timeline.refresh()
        wait_for_update()
        assert calls == [(track.path, 2), (track.path, 1)]
        assert waveforms._data == {(track.path, 1): (1,)}
        project.audio_tracks.clear()
        timeline.refresh()
        assert not waveforms._data
    finally:
        timeline.close()
        app.processEvents()
