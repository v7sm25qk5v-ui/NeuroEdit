from __future__ import annotations

import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QSettings, QSize, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QPushButton, QStyle, QWidget

ThemeMode = Literal["light", "dark", "system"]
ResolvedTheme = Literal["light", "dark"]

THEME_SETTING_KEY = "appearance/themeMode"


@dataclass(frozen=True)
class ThemeTokens:
    bg_primary: str
    bg_secondary: str
    bg_tertiary: str
    bg_card: str
    bg_hover: str
    selected: str
    selected_ink: str
    selected_border: str
    border: str
    border_bright: str
    primary: str
    primary_hover: str
    accent_cyan: str
    accent_emerald: str
    accent_amber: str
    accent_red: str
    accent_slides: str
    selection_outline: str
    text_primary: str
    text_secondary: str
    text_muted: str
    text_dim: str
    on_primary: str
    on_primary_hover: str
    on_success: str
    video_canvas: str
    timeline_video: str
    timeline_audio: str
    timeline_slides: str
    timeline_markers: str
    playhead: str


LIGHT_THEME = ThemeTokens(
    bg_primary="#f2f5f9",
    bg_secondary="#f9fbfd",
    bg_tertiary="#ebf1f7",
    bg_card="#ffffff",
    bg_hover="#e5edf5",
    selected="#dfedfc",
    selected_ink="#173f69",
    selected_border="#5683af",
    border="#d6e0eb",
    border_bright="#a3b8cd",
    primary="#233954",
    primary_hover="#324f70",
    accent_cyan="#2f6690",
    accent_emerald="#276749",
    accent_amber="#76500f",
    accent_red="#9f2f24",
    accent_slides="#76588a",
    selection_outline="#2a6fb0",
    text_primary="#162738",
    text_secondary="#344a60",
    text_muted="#506378",
    text_dim="#5a6c80",
    on_primary="#ffffff",
    on_primary_hover="#ffffff",
    on_success="#ffffff",
    video_canvas="#15171a",
    timeline_video="#6f9cc4",
    timeline_audio="#7aa58e",
    timeline_slides="#a38bb5",
    timeline_markers="#b8914a",
    playhead="#9f2f24",
)

DARK_THEME = ThemeTokens(
    bg_primary="#14191f",
    bg_secondary="#1b222b",
    bg_tertiary="#212b36",
    bg_card="#28323e",
    bg_hover="#313e4e",
    selected="#243f5c",
    selected_ink="#e0efff",
    selected_border="#79a8d8",
    border="#354252",
    border_bright="#54677b",
    primary="#a1c9ef",
    primary_hover="#bdddfb",
    accent_cyan="#7cc0dc",
    accent_emerald="#3ccf93",
    accent_amber="#f5b23d",
    accent_red="#f26b6b",
    accent_slides="#b6a0dc",
    selection_outline="#FFD60A",
    text_primary="#e7eaee",
    text_secondary="#b4bcc5",
    text_muted="#9ba5b0",
    text_dim="#91a2b5",
    on_primary="#15181b",
    on_primary_hover="#15181b",
    on_success="#06281a",
    video_canvas="#000000",
    timeline_video="#8fb4d8",
    timeline_audio="#7fb89c",
    timeline_slides="#b6a0dc",
    timeline_markers="#f5b23d",
    playhead="#f26b6b",
)

THEMES: dict[ResolvedTheme, ThemeTokens] = {
    "light": LIGHT_THEME,
    "dark": DARK_THEME,
}

VALID_THEME_MODES: tuple[ThemeMode, ...] = ("light", "dark", "system")


def _settings(settings: QSettings | None = None) -> QSettings:
    return settings or QSettings("NeuroEdit", "Desktop")


def theme_preference_exists(settings: QSettings | None = None) -> bool:
    return _settings(settings).contains(THEME_SETTING_KEY)


def stored_theme_mode(settings: QSettings | None = None) -> ThemeMode:
    raw = _settings(settings).value(THEME_SETTING_KEY, "light")
    value = str(raw).lower()
    if value in VALID_THEME_MODES:
        return value  # type: ignore[return-value]
    return "light"


def save_theme_mode(mode: ThemeMode, settings: QSettings | None = None) -> None:
    if mode not in VALID_THEME_MODES:
        raise ValueError(f"Unknown theme mode: {mode}")
    _settings(settings).setValue(THEME_SETTING_KEY, mode)


def system_theme_mode(app: QGuiApplication | None = None) -> ResolvedTheme:
    app = app or QGuiApplication.instance()
    if app is None:
        return "light"
    try:
        scheme = app.styleHints().colorScheme()
    except AttributeError:
        return "light"
    return "dark" if scheme == Qt.ColorScheme.Dark else "light"


def resolve_theme_mode(
    mode: ThemeMode | None = None,
    *,
    system_mode: ResolvedTheme | None = None,
) -> ResolvedTheme:
    mode = mode or stored_theme_mode()
    if mode == "system":
        return system_mode or system_theme_mode()
    return mode


def _rgba(hex_color: str, alpha: float) -> str:
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


# ── Shape / spacing scale (px) ──────────────────────────────────────────────
RADIUS_SM = 5
RADIUS_MD = 6
RADIUS_LG = 12
SPACE_XS, SPACE_SM, SPACE_MD, SPACE_LG = 4, 8, 12, 16
ICON_SM, ICON_MD = 18, 32


def set_color_key(button: QPushButton, color: str) -> None:
    """Keep the actual annotation color separate from the readable button label."""
    swatch = QPixmap(10, 10)
    swatch.fill(QColor(color))
    button.setIcon(QIcon(swatch))
    button.setIconSize(swatch.size())


def motion_enabled(widget: QWidget) -> bool:
    """Whether this widget is on screen and the system style allows animation."""
    return widget.isVisible() and bool(
        widget.style().styleHint(QStyle.StyleHint.SH_Widget_Animate, None, widget)
    )


def set_symbol(
    button: QPushButton, name: str, *, icon_only: bool = False, color: str | None = None,
) -> None:
    """Use a native Mac symbol when available, keeping the existing text fallback.

    Symbols follow the theme's text color unless `color` is given.
    """
    if sys.platform != "darwin":
        return
    icon = QIcon.fromTheme(name)
    if icon.isNull():
        return
    if color is not None:
        pixmap = icon.pixmap(QSize(32, 32))
        painter = QPainter(pixmap)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(pixmap.rect(), QColor(color))
        painter.end()
        icon = QIcon(pixmap)
    button.setIcon(icon)
    button.setIconSize(QSize(15, 15))
    if icon_only:
        if not button.accessibleName():
            button.setAccessibleName(button.toolTip() or button.text())
        button.setText("")


_ICON_DIR = Path(tempfile.gettempdir()) / "neuroedit-ui-icons"
_CHEVRON_POINTS = {"up": "2,6.5 5,3.5 8,6.5", "down": "2,3.5 5,6.5 8,3.5", "check": "2,5.2 4.2,7.4 8,2.8"}


def _chevron_icon(direction: str, color: str) -> str:
    """Write a themed chevron SVG for QSS ``image: url(...)`` and return its path."""
    path = _ICON_DIR / f"chevron-{direction}-{color.lstrip('#').lower()}.svg"
    if not path.exists():
        _ICON_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" width="10" height="10">'
            f'<polyline points="{_CHEVRON_POINTS[direction]}" fill="none" stroke="{color}"'
            ' stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
            encoding="utf-8",
        )
    return path.as_posix()


def _build_stylesheet(t: ThemeTokens) -> str:
    mono = {"darwin": "Menlo", "win32": "Consolas"}.get(sys.platform, "monospace")
    up = _chevron_icon("up", t.text_secondary)
    down = _chevron_icon("down", t.text_secondary)
    up_dim = _chevron_icon("up", t.text_dim)
    down_dim = _chevron_icon("down", t.text_dim)
    check = _chevron_icon("check", t.on_primary)
    check_dim = _chevron_icon("check", t.text_dim)
    return f"""
QMainWindow,
QWidget#appRoot {{
    background: {t.bg_primary};
    color: {t.text_primary};
}}

QWidget {{
    color: {t.text_primary};
    selection-background-color: {t.primary};
    selection-color: {t.on_primary};
}}

QWidget#appHeader {{
    background: {t.bg_secondary};
    border-bottom: 1px solid {t.border};
}}

QFrame[role="headerDivider"] {{ border: none; background: {t.border}; }}

QLineEdit#caseName {{
    background: transparent;
    border-color: transparent;
    font-size: 14px;
    font-weight: 600;
}}
QLineEdit#caseName:hover {{ background: {t.bg_hover}; }}
QLineEdit#caseName:focus {{ background: {t.bg_card}; border-color: {t.selection_outline}; }}

QStatusBar {{
    background: {t.bg_primary};
    border-top: 1px solid {t.border};
    color: {t.text_muted};
    font-size: 12px;
}}

QLabel {{
    color: {t.text_secondary};
}}

QLabel[role="title"] {{
    color: {t.text_primary};
    font-size: 15px;
    font-weight: 700;
}}

QLabel[role="muted"] {{
    color: {t.text_muted};
    font-size: 12px;
}}

QLabel[role="section"] {{
    font-size: 13px;
    font-weight: 600;
    color: {t.text_primary};
}}

QLabel[role="timecode"], QLabel[role="recordTimer"] {{
    font-family: "{mono}";
    font-size: 13px;
    color: {t.text_primary};
}}
QLabel[role="recordTimer"] {{ font-size: 24px; font-weight: 600; }}

QProgressBar#reviewProgress, QProgressBar#samProgress {{
    background: {t.selected};
    border: none;
    border-radius: 2px;
}}
QProgressBar#reviewProgress::chunk, QProgressBar#samProgress::chunk {{
    background: {t.accent_cyan};
    border-radius: 2px;
}}

QFrame#controlsBar,
TimelineWidget,
RichTimelineWidget {{
    background: {t.bg_secondary};
    border-top: 1px solid {t.border};
}}

QWidget#timelineToolbar {{ background: {t.bg_secondary}; }}

QStackedWidget#rightPanel {{
    background: {t.bg_secondary};
    border-left: 1px solid {t.border};
}}

SamPanel,
LabelsPanel,
SlideEditorPanel,
AudioPanel,
QTextEdit#infoPanel {{
    background: {t.bg_secondary};
}}

QPushButton,
QToolButton {{
    background: {t.bg_card};
    border: 1px solid {t.border};
    border-radius: {RADIUS_MD}px;
    color: {t.text_primary};
    padding: 6px 10px;
    font-weight: 500;
}}

QPushButton#playButton {{ border-radius: 19px; }}
QPushButton#exportButton {{ padding: 0 16px; }}

QPushButton[role="quietAction"] {{
    background: transparent;
    border-color: transparent;
    color: {t.text_secondary};
    padding: 4px 7px;
}}

QPushButton[importAction="true"] {{
    text-align: left;
    padding-left: 10px;
}}

QPushButton[role="iconButton"] {{
    background: transparent;
    border-color: transparent;
    color: {t.text_muted};
    font-size: 15px;
    padding: 0;
}}

QPushButton[role="rateButton"] {{
    background: {t.bg_tertiary};
    color: {t.text_secondary};
    font-size: 11px;
    padding: 0;
}}

QPushButton[role="panelTab"] {{
    background: transparent;
    border: 1px solid transparent;
    color: {t.text_secondary};
    padding: 5px 7px;
}}

QWidget#panelSwitch {{
    background: {t.bg_tertiary};
    border: 1px solid {t.border};
    border-radius: {RADIUS_MD + 2}px;
}}

QPushButton[role="panelTab"]:hover {{
    background: {t.bg_hover};
    border-color: {t.border};
    color: {t.text_primary};
}}

QPushButton:hover,
QToolButton:hover,
QPushButton[role="quietAction"]:hover,
QPushButton[role="iconButton"]:hover,
QPushButton[role="rateButton"]:hover {{
    background: {t.bg_hover};
    border-color: {t.border_bright};
    color: {t.text_primary};
}}

QPushButton:checked,
QToolButton:checked,
QPushButton[role="iconButton"]:checked,
QPushButton[variant="primary"] {{
    font-weight: 600;
    background: {t.primary};
    border-color: {t.primary};
    color: {t.on_primary};
}}

QPushButton:pressed,
QToolButton:pressed,
QPushButton[role="iconButton"]:pressed,
QPushButton[role="rateButton"]:pressed {{
    background: {t.bg_tertiary};
    border-color: {t.border_bright};
}}

QPushButton:checked:hover,
QToolButton:checked:hover,
QPushButton[role="iconButton"]:checked:hover,
QPushButton[variant="primary"]:hover,
QPushButton:checked:pressed,
QToolButton:checked:pressed,
QPushButton[role="iconButton"]:checked:pressed,
QPushButton[variant="primary"]:pressed {{
    background: {t.primary_hover};
    border-color: {t.primary_hover};
    color: {t.on_primary_hover};
}}

QPushButton[role="panelTab"]:checked,
QPushButton[role="choice"]:checked {{
    background: {t.selected};
    border-color: {t.selected_border};
    color: {t.selected_ink};
    font-weight: 600;
}}

QCheckBox, QRadioButton {{ spacing: 6px; }}
QCheckBox::indicator:unchecked {{
    width: 13px;
    height: 13px;
    border: 1px solid {t.text_dim};
    border-radius: 3px;
    background: {t.bg_card};
}}
QCheckBox::indicator:unchecked:hover, QCheckBox::indicator:unchecked:focus {{
    border-color: {t.selection_outline};
    background: {t.selected};
}}
QCheckBox::indicator:unchecked:disabled {{
    border-color: {t.border_bright};
    background: {t.bg_primary};
}}
QCheckBox::indicator:checked {{
    width: 13px;
    height: 13px;
    border: 1px solid {t.primary};
    border-radius: 3px;
    background: {t.primary};
    image: url("{check}");
}}
QCheckBox::indicator:checked:hover, QCheckBox::indicator:checked:focus {{
    border-color: {t.selection_outline};
}}
QCheckBox::indicator:checked:disabled {{
    border-color: {t.border_bright};
    background: {t.bg_primary};
    image: url("{check_dim}");
}}
QCheckBox:hover,
QRadioButton:hover {{
    color: {t.text_primary};
}}

QPushButton[variant="cyan"] {{
    background: {_rgba(t.accent_cyan, 0.10)};
    border-color: {_rgba(t.accent_cyan, 0.35)};
    color: {t.accent_cyan};
}}

QPushButton[variant="emerald"] {{
    background: {_rgba(t.accent_emerald, 0.15)};
    border-color: {_rgba(t.accent_emerald, 0.45)};
    color: {t.accent_emerald};
}}

QPushButton[variant="emerald"]:hover {{
    background: {t.accent_emerald};
    border-color: {t.accent_emerald};
    color: {t.on_success};
}}

QPushButton[variant="amber"] {{
    background: {_rgba(t.accent_amber, 0.12)};
    border-color: {_rgba(t.accent_amber, 0.35)};
    color: {t.accent_amber};
}}

QPushButton[variant="danger"] {{
    background: {_rgba(t.accent_red, 0.10)};
    border-color: {_rgba(t.accent_red, 0.28)};
    color: {t.accent_red};
}}

QPushButton:enabled:focus,
QPushButton[role]:enabled:focus,
QToolButton:enabled:focus,
QPushButton[role="iconButton"]:enabled:focus {{
    border-color: {t.selection_outline};
    outline: none;
}}

/* A 1px ring disappears against a solid fill. */
QPushButton[variant="primary"]:enabled:focus {{ border: 2px solid {t.selection_outline}; padding: 5px 9px; }}
QPushButton#exportButton:enabled:focus {{ padding: 0 15px; }}
QPushButton#playButton:enabled:focus {{ padding: 0; }}

QPushButton:disabled,
QToolButton:disabled,
QPushButton[role]:disabled,
QPushButton[variant]:disabled {{
    color: {t.text_dim};
    background: {t.bg_secondary};
    border-color: {t.border};
}}

QPushButton[role="iconButton"]:disabled {{
    background: transparent;
    border-color: transparent;
}}

QLineEdit,
QComboBox,
QTextEdit,
QListWidget,
QSpinBox,
QDoubleSpinBox {{
    background: {t.bg_card};
    border: 1px solid {t.border};
    border-radius: {RADIUS_MD}px;
    color: {t.text_primary};
    padding: 7px 9px;
}}

QSpinBox,
QDoubleSpinBox {{
    padding-right: 30px;
}}

QAbstractSpinBox::up-button,
QAbstractSpinBox::down-button {{
    subcontrol-origin: border;
    width: 24px;
    border: none;
    border-left: 1px solid {t.border};
    background: transparent;
}}

QAbstractSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: {RADIUS_MD - 1}px;
}}

QAbstractSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: {RADIUS_MD - 1}px;
}}

QAbstractSpinBox::up-button:hover,
QAbstractSpinBox::down-button:hover {{
    background: {t.bg_hover};
}}

QAbstractSpinBox::up-button:pressed,
QAbstractSpinBox::down-button:pressed {{
    background: {t.border};
}}

QAbstractSpinBox::up-arrow {{
    image: url("{up}");
    width: 10px;
    height: 10px;
}}

QAbstractSpinBox::down-arrow {{
    image: url("{down}");
    width: 10px;
    height: 10px;
}}

QAbstractSpinBox::up-arrow:disabled,
QAbstractSpinBox::up-arrow:off {{
    image: url("{up_dim}");
}}

QAbstractSpinBox::down-arrow:disabled,
QAbstractSpinBox::down-arrow:off {{
    image: url("{down_dim}");
}}

QLineEdit:focus,
QComboBox:focus,
QTextEdit:focus,
QListWidget:focus,
QSpinBox:focus,
QDoubleSpinBox:focus {{
    border-color: {t.primary};
}}

QComboBox {{
    padding-right: 30px;
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    border: none;
    width: 28px;
}}

QComboBox::down-arrow {{
    image: url("{down}");
    width: 10px;
    height: 10px;
}}

QComboBox::down-arrow:disabled {{
    image: url("{down_dim}");
}}

QComboBox QAbstractItemView {{
    background: {t.bg_tertiary};
    border: 1px solid {t.border_bright};
    border-radius: {RADIUS_MD}px;
    color: {t.text_primary};
    selection-background-color: {t.primary};
    selection-color: {t.on_primary};
}}

QListWidget {{
    outline: none;
    padding: 3px;
}}

QListWidget#mediaClips {{
    padding: 1px;
    border-color: transparent;
    background: transparent;
}}
QListWidget#mediaClips:focus {{ border-color: {t.selection_outline}; }}

QTreeView#mediaFiles {{
    background: transparent;
    border: none;
    outline: none;
}}
QTreeView#mediaFiles::item {{ padding: 3px 2px; color: {t.text_secondary}; }}
QTreeView#mediaFiles::item:hover {{ background: {t.bg_hover}; color: {t.text_primary}; }}
QTreeView#mediaFiles::item:selected {{ background: {t.selected}; color: {t.selected_ink}; }}

QListWidget::item {{
    border: 1px solid transparent;
    border-radius: {RADIUS_SM}px;
    padding: 6px 9px;
    margin: 1px;
    color: {t.text_secondary};
}}

QListWidget::item:hover {{
    background: {t.bg_hover};
    border-color: {t.border};
    color: {t.text_primary};
}}

QListWidget::item:selected {{
    background: {t.selected};
    border-color: {t.selected_border};
    color: {t.selected_ink};
}}

QSlider::groove:horizontal {{
    height: 4px;
    background: {t.border};
    border-radius: 2px;
}}

QSlider::sub-page:horizontal {{
    background: {t.primary};
    border-radius: 2px;
}}

QSlider::handle:horizontal {{
    background: {t.bg_secondary};
    border: 2px solid {t.primary};
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 7px;
}}

QSplitter::handle {{ background: {t.bg_secondary}; }}
QSplitter::handle:hover {{ background: {t.selected_border}; }}

QScrollBar {{
    background: transparent;
    border: none;
    border-radius: 6px;
    margin: 0;
}}

QScrollBar:vertical {{ width: 12px; }}
QScrollBar:horizontal {{ height: 12px; }}

QScrollBar::handle {{
    background: {t.border_bright};
    border: 3px solid transparent;
    background-clip: padding;
    border-radius: 6px;
}}

QScrollBar::handle:vertical {{ min-height: 28px; }}
QScrollBar::handle:horizontal {{ min-width: 28px; }}
QScrollBar::handle:hover {{ background: {t.text_muted}; }}
QScrollBar::handle:pressed {{ background: {t.text_secondary}; }}
QScrollBar::handle:focus {{ background: {t.primary}; }}
QScrollBar::handle:disabled {{ background: {t.border_bright}; }}

QScrollBar::add-line,
QScrollBar::sub-line {{
    border: none;
    width: 0;
    height: 0;
    background: transparent;
}}

QScrollBar::add-page,
QScrollBar::sub-page,
QAbstractScrollArea::corner {{
    background: transparent;
}}

QMenu {{
    background: {t.bg_card};
    border: 1px solid {t.border};
    color: {t.text_primary};
    padding: 4px;
}}

QMenu::item:selected {{
    background: {t.selected};
    color: {t.selected_ink};
    border-radius: {RADIUS_SM}px;
}}
"""


def _apply_tokens(t: ThemeTokens) -> None:
    global BG_PRIMARY, BG_SECONDARY, BG_TERTIARY, BG_CARD, BG_HOVER
    global BORDER, BORDER_BRIGHT, PRIMARY, PRIMARY_HOVER
    global ACCENT_CYAN, ACCENT_EMERALD, ACCENT_AMBER, ACCENT_RED, ACCENT_SLIDES
    global ON_PRIMARY, SELECTION_OUTLINE, TEXT_PRIMARY, TEXT_SECONDARY, TEXT_MUTED, TEXT_DIM
    global SURFACE, SURFACE_RAISED, SURFACE_SUNKEN, SURFACE_HEADER
    global ACCENT_PRIMARY, ACCENT_CLINICAL, BORDER_SUBTLE, FOCUS_RING
    global DANGER, WARNING, SUCCESS, VIDEO_CANVAS
    global TIMELINE_VIDEO, TIMELINE_AUDIO, TIMELINE_SLIDES, TIMELINE_MARKERS, PLAYHEAD
    global APP_STYLESHEET

    BG_PRIMARY = t.bg_primary
    BG_SECONDARY = t.bg_secondary
    BG_TERTIARY = t.bg_tertiary
    BG_CARD = t.bg_card
    BG_HOVER = t.bg_hover
    BORDER = t.border
    BORDER_BRIGHT = t.border_bright
    PRIMARY = t.primary
    PRIMARY_HOVER = t.primary_hover
    ON_PRIMARY = t.on_primary
    ACCENT_CYAN = t.accent_cyan
    ACCENT_EMERALD = t.accent_emerald
    ACCENT_AMBER = t.accent_amber
    ACCENT_RED = t.accent_red
    ACCENT_SLIDES = t.accent_slides
    SELECTION_OUTLINE = t.selection_outline
    TEXT_PRIMARY = t.text_primary
    TEXT_SECONDARY = t.text_secondary
    TEXT_MUTED = t.text_muted
    TEXT_DIM = t.text_dim

    SURFACE = BG_SECONDARY
    SURFACE_RAISED = BG_CARD
    SURFACE_SUNKEN = BG_PRIMARY
    SURFACE_HEADER = BG_TERTIARY
    ACCENT_PRIMARY = PRIMARY
    ACCENT_CLINICAL = ACCENT_CYAN
    BORDER_SUBTLE = BORDER
    FOCUS_RING = PRIMARY
    DANGER = ACCENT_RED
    WARNING = ACCENT_AMBER
    SUCCESS = ACCENT_EMERALD
    VIDEO_CANVAS = t.video_canvas
    TIMELINE_VIDEO = t.timeline_video
    TIMELINE_AUDIO = t.timeline_audio
    TIMELINE_SLIDES = t.timeline_slides
    TIMELINE_MARKERS = t.timeline_markers
    PLAYHEAD = t.playhead
    APP_STYLESHEET = _build_stylesheet(t)


# Export the default light tokens at import time. App startup may switch this
# before UI modules are imported.
_apply_tokens(LIGHT_THEME)

EXPORTED_COLOR_NAMES = (
    "BG_PRIMARY", "BG_SECONDARY", "BG_TERTIARY", "BG_CARD", "BG_HOVER",
    "BORDER", "BORDER_BRIGHT", "PRIMARY", "PRIMARY_HOVER", "ON_PRIMARY",
    "ACCENT_CYAN", "ACCENT_EMERALD", "ACCENT_AMBER", "ACCENT_RED", "ACCENT_SLIDES",
    "SELECTION_OUTLINE", "TEXT_PRIMARY", "TEXT_SECONDARY", "TEXT_MUTED", "TEXT_DIM",
    "SURFACE", "SURFACE_RAISED", "SURFACE_SUNKEN", "SURFACE_HEADER",
    "ACCENT_PRIMARY", "ACCENT_CLINICAL", "BORDER_SUBTLE", "FOCUS_RING",
    "DANGER", "WARNING", "SUCCESS", "VIDEO_CANVAS",
    "TIMELINE_VIDEO", "TIMELINE_AUDIO", "TIMELINE_SLIDES", "TIMELINE_MARKERS",
    "PLAYHEAD",
)

def _ui_font() -> QFont:
    """Platform-native UI font."""
    if sys.platform == "darwin":
        return QFont(".AppleSystemUIFont", 12)
    if sys.platform == "win32":
        return QFont("Segoe UI", 9)
    return QFont("Sans Serif", 10)


def apply_app_style(app: QApplication, mode: ThemeMode | None = None) -> ResolvedTheme:
    resolved = resolve_theme_mode(mode)
    tokens = THEMES[resolved]
    _apply_tokens(tokens)

    # Setting the same style again restyles every widget before the new
    # stylesheet restyles them all once more.
    if not app.styleSheet():
        app.setStyle("Fusion")
    app.setFont(_ui_font())

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG_PRIMARY))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.Base, QColor(BG_CARD))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(BG_HOVER))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(BG_TERTIARY))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT_PRIMARY))
    palette.setColor(QPalette.ColorRole.Button, QColor(BG_CARD))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT_SECONDARY))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(PRIMARY))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(tokens.on_primary))
    app.setPalette(palette)
    app.setStyleSheet(APP_STYLESHEET)
    return resolved
