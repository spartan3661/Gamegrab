"""
Dark theme for Gamegrab: colour palette, application stylesheet, icon glyphs,
and a dark native title bar on Windows.
"""
import sys

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QStyleFactory, QWidget

# ---- palette ---------------------------------------------------------------
BG = "#0e1014"
SURFACE = "#15181f"
SURFACE_2 = "#1c2029"
SURFACE_3 = "#252a35"
BORDER = "#2a2f3b"
TEXT = "#e7e9ef"
MUTED = "#8a92a6"
ACCENT = "#7c6cff"
ACCENT_HOVER = "#9184ff"
ACCENT_PRESSED = "#6a59f0"
DANGER = "#ff6b7a"
SUCCESS = "#4ad7a1"

# ---- fonts -----------------------------------------------------------------
_UI_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "Noto Sans", "Arial"]
_JP_FAMILIES = ["Noto Sans JP", "Yu Gothic UI", "Meiryo UI", "Meiryo", "MS Gothic"]
_ICON_FAMILIES = ["Segoe Fluent Icons", "Segoe MDL2 Assets"]


def _first_available(candidates):
    available = set(QFontDatabase.families())
    return next((f for f in candidates if f in available), None)


def ui_font_family() -> str:
    return _first_available(_UI_FAMILIES) or QFont().family()


def jp_font_family() -> str:
    """A family that renders Japanese well, for showing original text."""
    return _first_available(_JP_FAMILIES) or ui_font_family()


# ---- icons -----------------------------------------------------------------
class Glyph:
    """Code points in Segoe Fluent Icons / Segoe MDL2 Assets."""
    REFRESH = 0xE72C
    CAMERA = 0xE722
    SETTINGS = 0xE713
    TRANSLATE = 0xE8C1
    COPY = 0xE8C8
    MONITOR = 0xE7F4


def glyph_icon(code: int, color: str = TEXT, px: int = 16) -> QIcon:
    """
    Render an icon-font glyph as a QIcon (with a dimmed disabled state).
    Returns an empty icon when no icon font has the glyph, so buttons fall
    back to their text alone.
    """
    family = _first_available(_ICON_FAMILIES)
    if family is None:
        return QIcon()
    font = QFont(family)
    font.setPixelSize(px)
    if not QFontMetricsF(font).inFontUcs4(code):
        return QIcon()

    icon = QIcon()
    for mode, c in ((QIcon.Mode.Normal, color), (QIcon.Mode.Disabled, MUTED)):
        scale = 2  # render at 2x so icons stay sharp on high-DPI screens
        pm = QPixmap(px * scale, px * scale)
        pm.setDevicePixelRatio(scale)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(font)
        p.setPen(QColor(c))
        p.drawText(QRect(0, 0, px, px), Qt.AlignmentFlag.AlignCenter, chr(code))  # logical px
        p.end()
        icon.addPixmap(pm, mode)
    return icon


def glyph_font(px: int) -> QFont | None:
    family = _first_available(_ICON_FAMILIES)
    if family is None:
        return None
    font = QFont(family)
    font.setPixelSize(px)
    return font


# ---- stylesheet ------------------------------------------------------------
STYLESHEET = f"""
* {{
    outline: none;
}}
QWidget {{
    color: {TEXT};
    font-size: 10pt;
}}
QMainWindow, QDialog {{
    background: {BG};
}}
QFrame#TopBar {{
    background: {SURFACE};
    border-bottom: 1px solid {BORDER};
}}
QLabel#Wordmark {{
    font-size: 13pt;
    font-weight: 600;
    color: {TEXT};
    padding-right: 8px;
}}
QLabel#Muted {{
    color: {MUTED};
}}
QLabel#SectionTitle {{
    font-weight: 600;
}}
QLabel#Badge {{
    background: {SURFACE_3};
    color: {MUTED};
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 9pt;
}}

/* buttons */
QPushButton, QToolButton {{
    background: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 7px;
    padding: 6px 12px;
}}
QPushButton:hover, QToolButton:hover {{
    background: {SURFACE_3};
}}
QPushButton:pressed, QToolButton:pressed {{
    background: {BORDER};
}}
QPushButton:disabled, QToolButton:disabled {{
    color: {MUTED};
    background: {SURFACE};
    border-color: {SURFACE_3};
}}
QPushButton#Primary {{
    background: {ACCENT};
    border: 1px solid {ACCENT};
    color: white;
    font-weight: 600;
}}
QPushButton#Primary:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton#Primary:pressed {{
    background: {ACCENT_PRESSED};
}}
QPushButton#Primary:disabled {{
    background: {SURFACE_3};
    border-color: {SURFACE_3};
    color: {MUTED};
}}
QToolButton#IconButton {{
    padding: 6px;
    min-width: 20px;
    min-height: 20px;
}}

/* segmented control for overlay styles */
QFrame#SegmentGroup {{
    background: {BG};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QPushButton#Segment {{
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 5px 11px;
    color: {MUTED};
}}
QPushButton#Segment:hover {{
    color: {TEXT};
    background: {SURFACE_2};
}}
QPushButton#Segment:checked {{
    background: {SURFACE_3};
    color: {TEXT};
    font-weight: 600;
}}

/* live mode toggle + delay */
QPushButton#LiveToggle {{
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 5px 11px;
    color: {MUTED};
}}
QPushButton#LiveToggle:hover {{
    color: {TEXT};
    background: {SURFACE_2};
}}
QPushButton#LiveToggle:checked {{
    background: rgba(255, 107, 122, 0.16);
    color: {DANGER};
    font-weight: 600;
}}
QDoubleSpinBox#LiveDelay {{
    background: transparent;
    border: none;
    color: {TEXT};
    padding: 2px 4px;
    border-radius: 5px;
}}
QDoubleSpinBox#LiveDelay:hover {{
    background: {SURFACE_2};
}}

/* inputs */
QComboBox, QLineEdit {{
    background: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 7px;
    padding: 5px 10px;
    selection-background-color: {ACCENT};
}}
QComboBox:hover, QLineEdit:hover {{
    border-color: {SURFACE_3};
    background: {SURFACE_3};
}}
QComboBox:focus, QLineEdit:focus {{
    border-color: {ACCENT};
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox QAbstractItemView {{
    background: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px;
    selection-background-color: {SURFACE_3};
    selection-color: {TEXT};
}}

/* side panel */
QFrame#SidePanel {{
    background: {SURFACE};
    border-left: 1px solid {BORDER};
}}
QListView {{
    background: transparent;
    border: none;
}}

/* canvas surround */
QFrame#CanvasFrame {{
    background: {BG};
}}

QSplitter::handle {{
    background: {BORDER};
}}
QSplitter::handle:hover {{
    background: {ACCENT};
}}

/* scrollbars */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {SURFACE_3};
    border-radius: 3px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background: {MUTED};
}}
QScrollBar::add-line, QScrollBar::sub-line,
QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
    height: 0;
    width: 0;
}}

QStatusBar {{
    background: {SURFACE};
    border-top: 1px solid {BORDER};
    color: {MUTED};
}}
QStatusBar::item {{
    border: none;
}}
QStatusBar QLabel {{
    padding: 3px 10px;
}}
QLabel#Status[kind="error"] {{
    color: {DANGER};
}}
QLabel#Status[kind="success"] {{
    color: {SUCCESS};
}}
QLabel#Status[kind="busy"] {{
    color: {ACCENT_HOVER};
}}

QToolTip {{
    background: {SURFACE_2};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 6px 8px;
}}
QMenu {{
    background: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background: {SURFACE_3};
}}
"""


def _palette() -> QPalette:
    pal = QPalette()
    roles = {
        QPalette.ColorRole.Window: BG,
        QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: SURFACE_2,
        QPalette.ColorRole.AlternateBase: SURFACE,
        QPalette.ColorRole.Text: TEXT,
        QPalette.ColorRole.Button: SURFACE_2,
        QPalette.ColorRole.ButtonText: TEXT,
        QPalette.ColorRole.Highlight: ACCENT,
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.ToolTipBase: SURFACE_2,
        QPalette.ColorRole.ToolTipText: TEXT,
        QPalette.ColorRole.PlaceholderText: MUTED,
        QPalette.ColorRole.Link: ACCENT_HOVER,
    }
    for role, colour in roles.items():
        pal.setColor(role, QColor(colour))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(MUTED))
    return pal


# ---- dark native title bar (Windows 10 20H1+ / 11) -------------------------
def set_dark_title_bar(widget: QWidget):
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = int(widget.winId())
        value = ctypes.c_int(1)
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(value), ctypes.sizeof(value)
        )
    except Exception:
        pass  # purely cosmetic


class _DarkTitleBarFilter(QObject):
    """Gives every top-level window (main window, dialogs) a dark title bar."""
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
            if not obj.property("_darkTitleBar"):
                obj.setProperty("_darkTitleBar", True)
                set_dark_title_bar(obj)
        return False


def apply_theme(app: QApplication):
    app.setStyle(QStyleFactory.create("Fusion"))
    app.setPalette(_palette())
    font = QFont(ui_font_family())
    font.setPointSizeF(10)
    app.setFont(font)
    app.setStyleSheet(STYLESHEET)
    app._dark_title_filter = _DarkTitleBarFilter(app)  # keep a reference
    app.installEventFilter(app._dark_title_filter)
