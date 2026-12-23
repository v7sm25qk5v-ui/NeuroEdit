"""Play the finished MP4 independently of the editable timeline."""
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout

from neuroedit_desktop.ui.main_window_utils import format_time


class ExportReviewDialog(QDialog):
    def __init__(self, path: Path, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Review export — {path.name}")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(820, 540)
        self.hint = QLabel("Opening the exported video…")
        self.hint.setWordWrap(True)
        video = QVideoWidget()
        video.setMinimumSize(320, 180)
        self.player = QMediaPlayer(self)
        self.player.setVideoOutput(video)
        self.player.setAudioOutput(QAudioOutput(self))

        self.play = QPushButton("Play")
        self.play.setProperty("variant", "primary")
        self.play.setMinimumWidth(72)
        self.play.setEnabled(False)
        self.play.clicked.connect(self._toggle_play)
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setAccessibleName("Position in exported video")
        self.seek.setEnabled(False)
        self.seek.setSingleStep(1000)
        self.seek.setPageStep(5000)
        self.seek.valueChanged.connect(self.player.setPosition)
        self.time = QLabel()
        self.time.setProperty("role", "timecode")
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        controls = QHBoxLayout()
        controls.setSpacing(12)
        controls.addWidget(self.play)
        controls.addWidget(self.seek, 1)
        controls.addWidget(self.time)
        controls.addWidget(close)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)
        layout.addWidget(self.hint)
        layout.addWidget(video, 1)
        layout.addLayout(controls)

        self.player.durationChanged.connect(self.seek.setMaximum)
        self.player.positionChanged.connect(self._position_changed)
        self.player.playingChanged.connect(lambda playing: self.play.setText("Pause" if playing else "Play"))
        self.player.mediaStatusChanged.connect(self._status_changed)
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.player.pause()  # Show the first frame without playing audio.

    def _toggle_play(self) -> None:
        if self.player.isPlaying():
            self.player.pause()
        else:
            self.player.play()

    def _status_changed(self, status) -> None:
        if status == QMediaPlayer.MediaStatus.InvalidMedia:
            self.hint.setText("Cannot play this export. Check that the MP4 is available and readable.")
            self.play.setEnabled(False)
            self.seek.setEnabled(False)
        elif status == QMediaPlayer.MediaStatus.LoadedMedia:
            audio = "Listen for spoken identifiers." if self.player.hasAudio() else "No audio track."
            self.hint.setText(f"Check redactions and captions in the finished video. {audio}")
            self.play.setEnabled(True)
            self.seek.setEnabled(self.player.isSeekable())
            self._position_changed(self.player.position())

    def _position_changed(self, ms: int) -> None:
        if not self.seek.isSliderDown():
            with QSignalBlocker(self.seek):
                self.seek.setValue(ms)
        self.time.setText(f"{format_time(ms / 1000)} / {format_time(self.player.duration() / 1000)}")

    def done(self, result: int) -> None:
        self.player.stop()
        self.player.setSource(QUrl())
        super().done(result)
