from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import (
    QByteArray, QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, QVariantAnimation,
)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from neuroedit_desktop.ui import styles

_RESOURCES = Path(__file__).parent.parent / "resources"

# Brand wordmark face (see design_handoff): Space Grotesk 600 at -0.02em tracking.
_WORDMARK_FAMILY = "Space Grotesk"
_WORDMARK_FONT_PATHS = (
    _RESOURCES / "fonts" / "SpaceGrotesk-Medium.ttf",
    _RESOURCES / "fonts" / "SpaceGrotesk-Bold.ttf",
)
_wordmark_font_family: str | None = None
_wordmark_fonts_loaded = False


def _identity_mark_path(theme: str) -> Path:
    """The transparent aperture+scalpel mark SVG matched to the resolved theme."""
    name = "neuroedit-mark-dark.svg" if theme == "dark" else "neuroedit-mark-light.svg"
    return _RESOURCES / name


def _render_svg_pixmap(svg_path: Path, size: int) -> QPixmap | None:
    """Rasterize an SVG at device pixel ratio so the mark stays crisp on HiDPI displays."""
    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        return None
    app = QApplication.instance()
    dpr = app.devicePixelRatio() if app is not None else 1.0
    image = QImage(int(size * dpr), int(size * dpr), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def _load_wordmark_font_family() -> str | None:
    global _wordmark_font_family, _wordmark_fonts_loaded
    if _wordmark_fonts_loaded:
        return _wordmark_font_family
    _wordmark_fonts_loaded = True
    for path in _WORDMARK_FONT_PATHS:
        try:
            font_data = QByteArray(path.read_bytes())
        except OSError:
            continue
        font_id = QFontDatabase.addApplicationFontFromData(font_data)
        if font_id < 0:
            continue
        families = QFontDatabase.applicationFontFamilies(font_id)
        if _WORDMARK_FAMILY in families:
            _wordmark_font_family = _WORDMARK_FAMILY
    return _wordmark_font_family


def _wordmark_font(point_size: int) -> QFont:
    app = QApplication.instance()
    fallback = app.font().family() if app is not None else "Sans Serif"
    family = _load_wordmark_font_family() or fallback
    font = QFont(family, point_size)
    font.setWeight(QFont.Weight.DemiBold)  # 600
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    # -0.02em tracking: QFont spacing is a percentage of the natural spacing.
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 98.0)
    return font


class ApertureMark(QWidget):
    """The NeuroEdit mark, whose iris can open from closed to the finished logo."""

    def __init__(self, size: int, theme: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._ink = QColor("#eef3f0" if theme == "dark" else "#1a1714")
        self._svg = QSvgRenderer(str(_identity_mark_path(theme)), self)
        self._openness = 1.0
        self._animation = QVariantAnimation(self)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self.set_openness)

    def set_openness(self, value: float) -> None:
        self._openness = float(value)
        self.update()

    def open(self, start: float = 0.0, duration: int = 700) -> None:
        self._animation.stop()
        if not styles.motion_enabled(self):
            self.set_openness(1.0)
            return
        self._animation.setDuration(duration)
        self._animation.setStartValue(float(start))
        self._animation.setEndValue(1.0)
        self._animation.start()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(self.rect())
        if self._openness < 1.0:
            self._paint_iris(painter, bounds)
            # The scalpel arrives with the finished mark over the last third.
            painter.setOpacity(max(0.0, self._openness * 3 - 2))
        self._svg.render(painter, bounds)

    def _paint_iris(self, painter: QPainter, bounds: QRectF) -> None:
        """Same seven blades as the SVG, with the opening partly closed."""
        painter.save()
        painter.scale(bounds.width() / 108, bounds.height() / 108)
        painter.translate(54, 54)
        # Fully open before the finished mark fades in, so the outlines coincide.
        opened = min(1.0, self._openness * 1.5)
        radius = 3 + 15 * opened
        twist = -70 * (1 - opened)

        def at(distance: float, degrees: float) -> QPointF:
            angle = math.radians(degrees)
            return QPointF(distance * math.cos(angle), distance * math.sin(angle))

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self._ink, 4.5))
        painter.drawEllipse(QPointF(0, 0), 40, 40)
        pen = QPen(self._ink, 3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        corners = []
        for blade in range(7):
            angle = -90 + blade * 360 / 7
            corners.append(at(radius, angle + twist))
            path = QPainterPath(corners[-1])
            path.quadTo(at(31, angle + 22.5 + twist / 2), at(38.5, angle + 50))
            painter.drawPath(path)
        painter.setPen(QPen(self._ink, 2.4))
        painter.drawPolygon(QPolygonF(corners))
        painter.restore()


class StartupSplash(QWidget):
    """Brand card shown while the editor loads. It never delays the editor."""

    def __init__(self, theme: str) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(340, 240)
        self.mark = ApertureMark(104, theme, self)
        self.mark.set_openness(0.0)
        name = QLabel("NeuroEdit")
        name.setFont(_wordmark_font(24))
        name.setStyleSheet(f"color: {styles.TEXT_PRIMARY}; background: transparent;")
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.addStretch(1)
        layout.addWidget(self.mark, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(name, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(260)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.finished.connect(self.close)
        self._fade.finished.connect(self.deleteLater)

    def advance(self, openness: float) -> None:
        """Open the iris a step. Loading blocks the event loop, so paint now."""
        self.mark.set_openness(openness)
        self.repaint()

    def finish(self) -> None:
        """Reveal the editor behind the card."""
        if not styles.motion_enabled(self):
            self.close()
            self.deleteLater()
            return
        self.raise_()
        self.mark.open(self.mark._openness, 240)
        self._fade.start()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(styles.BORDER), 1))
        painter.setBrush(QColor(styles.BG_SECONDARY))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 18, 18)
