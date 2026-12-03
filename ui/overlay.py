"""
Drawing helpers for the translation overlay.

Overlays are drawn at display resolution, after the screen grab is scaled, so
translated text stays crisp no matter how large the source capture is.

Styles:
    BOXES        dark rounded labels over each piece of text
    REPLACE      text painted out with the surrounding colour and the
                 translation written in its place, in a matching colour
    HOVER        image left clean; boxes are outlined and the translation
                 (with the original) appears in a card on hover/selection
    SIDE_BY_SIDE original capture next to the REPLACE rendering
"""
from enum import Enum

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen

from . import theme

MIN_FONT_PX = 13        # never shrink text below this; grow the box instead
MAX_FONT_PX = 24
PADDING = 3
CORNER_RADIUS = 4
MIN_GROWN_WIDTH = 160   # width a box may expand to when its text won't fit

BOX_FILL = QColor(12, 12, 16, 220)
BOX_BORDER = QColor(255, 255, 255, 40)
TEXT_COLOR = QColor(245, 245, 245)
ACCENT = QColor(theme.ACCENT)
OUTLINE = QColor(124, 108, 255, 150)

TEXT_FLAGS = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap


class OverlayStyle(str, Enum):
    BOXES = "boxes"
    REPLACE = "replace"
    HOVER = "hover"
    SIDE_BY_SIDE = "side"

    @property
    def label(self) -> str:
        return {
            OverlayStyle.BOXES: "Boxes",
            OverlayStyle.REPLACE: "Replace",
            OverlayStyle.HOVER: "Hover",
            OverlayStyle.SIDE_BY_SIDE: "Side by side",
        }[self]

    @property
    def description(self) -> str:
        return {
            OverlayStyle.BOXES: "Translations in dark labels over the text",
            OverlayStyle.REPLACE: "Paint over the text and write the translation in its place",
            OverlayStyle.HOVER: "Keep the capture clean; show a translation when you point at text",
            OverlayStyle.SIDE_BY_SIDE: "Original capture next to the translated one",
        }[self]


# ---- fonts -----------------------------------------------------------------
_ui_family = None
_jp_family = None


def _overlay_font() -> QFont:
    global _ui_family
    if _ui_family is None:
        _ui_family = theme.ui_font_family()
    return QFont(_ui_family)


def _jp_font() -> QFont:
    global _jp_family
    if _jp_family is None:
        _jp_family = theme.jp_font_family()
    return QFont(_jp_family)


def _text_size(font: QFont, text: str, width: float) -> QRectF:
    return QFontMetricsF(font).boundingRect(QRectF(0, 0, max(width, 1.0), 1e6), TEXT_FLAGS, text)


# ---- layout ----------------------------------------------------------------
def fit_label(box: QRectF, text: str, bounds: QRectF) -> tuple[QRectF, QFont]:
    """
    Pick a font size for text inside box. Starts near the height of the source
    text and shrinks until it fits (wrapping). If it can't fit at MIN_FONT_PX,
    the box grows around its centre, kept inside bounds.
    """
    font = _overlay_font()
    inner_w = box.width() - 2 * PADDING
    inner_h = box.height() - 2 * PADDING
    start_px = int(max(MIN_FONT_PX, min(MAX_FONT_PX, box.height() * 0.75)))
    for px in range(start_px, MIN_FONT_PX - 1, -1):
        font.setPixelSize(px)
        need = _text_size(font, text, inner_w)
        if need.width() <= inner_w and need.height() <= inner_h:
            return QRectF(box), font

    # widen only as far as the text needs (up to MIN_GROWN_WIDTH) before wrapping
    one_line = QFontMetricsF(font).horizontalAdvance(text) + 2 * PADDING + 1
    width = max(box.width(), min(one_line, MIN_GROWN_WIDTH))
    width = min(width, bounds.width())
    need = _text_size(font, text, width - 2 * PADDING)
    width = min(max(width, need.width() + 2 * PADDING), bounds.width())
    height = min(need.height() + 2 * PADDING, bounds.height())
    centre = box.center()
    grown = QRectF(centre.x() - width / 2, centre.y() - height / 2, width, height)
    return clamp_rect(grown, bounds), font


def clamp_rect(rect: QRectF, bounds: QRectF) -> QRectF:
    r = QRectF(rect)
    r.moveLeft(min(max(r.left(), bounds.left()), bounds.right() - r.width()))
    r.moveTop(min(max(r.top(), bounds.top()), bounds.bottom() - r.height()))
    return r


# ---- colour sampling for REPLACE -------------------------------------------
def image_to_array(image: QImage) -> np.ndarray:
    """Copy a QImage into an (h, w, 4) RGBA uint8 array."""
    img = image.convertToFormat(QImage.Format.Format_RGBA8888)
    h, w, bpl = img.height(), img.width(), img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), dtype=np.uint8, count=bpl * h)
    return buf.reshape(h, bpl)[:, : w * 4].reshape(h, w, 4).copy()


def _luminance(rgb) -> float:
    def channel(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(float(v)) for v in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b) -> float:
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def estimate_colors(arr: np.ndarray, x: int, y: int, w: int, h: int) -> tuple[QColor, QColor]:
    """
    Estimate (background, text) colours for a detected text box.
    Background: median of a ring of pixels just outside the box.
    Text: the pixels inside the box that differ most from the background,
    replaced with black/white if that isn't legible.
    """
    H, W = arr.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0:
        return QColor(20, 20, 24), QColor(TEXT_COLOR)

    m = max(2, int(round(min(w, h) * 0.2)))
    rx0, ry0 = max(0, x0 - m), max(0, y0 - m)
    rx1, ry1 = min(W, x1 + m), min(H, y1 + m)
    region = arr[ry0:ry1, rx0:rx1, :3]
    mask = np.ones(region.shape[:2], dtype=bool)
    mask[y0 - ry0 : y1 - ry0, x0 - rx0 : x1 - rx0] = False
    ring = region[mask]
    if ring.size == 0:
        ring = region.reshape(-1, 3)
    bg = np.median(ring, axis=0)

    inner = arr[y0:y1, x0:x1, :3].reshape(-1, 3).astype(np.float32)
    fg = None
    dist = np.linalg.norm(inner - bg, axis=1)
    if dist.size and dist.max() > 48:
        fg = inner[dist >= np.percentile(dist, 85)].mean(axis=0)
    if fg is None or _contrast(fg, bg) < 3.0:
        fg = np.array([250, 250, 250]) if _luminance(bg) < 0.4 else np.array([16, 16, 20])

    return QColor(*(int(v) for v in bg)), QColor(*(int(v) for v in fg))


# ---- painters --------------------------------------------------------------
def draw_box_label(painter: QPainter, box: QRectF, text: str, bounds: QRectF, active: bool):
    """BOXES style: dark rounded label."""
    if not text:
        return
    rect, font = fit_label(box, text, bounds)
    painter.setPen(QPen(ACCENT, 2) if active else QPen(BOX_BORDER, 1))
    painter.setBrush(BOX_FILL)
    painter.drawRoundedRect(rect, CORNER_RADIUS, CORNER_RADIUS)
    painter.setFont(font)
    painter.setPen(TEXT_COLOR)
    painter.drawText(rect.adjusted(PADDING, PADDING, -PADDING, -PADDING), TEXT_FLAGS, text)


def draw_replaced(painter: QPainter, box: QRectF, text: str, bounds: QRectF,
                  bg: QColor, fg: QColor, active: bool):
    """REPLACE style: cover the original text, write the translation over it."""
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(bg)
    painter.drawRect(box.adjusted(-1, -1, 1, 1))
    if text:
        rect, font = fit_label(box, text, bounds)
        if rect != box:
            painter.drawRoundedRect(rect, 2, 2)  # grown: cover the extra area too
        painter.setFont(font)
        painter.setPen(fg)
        painter.drawText(rect.adjusted(PADDING, PADDING, -PADDING, -PADDING), TEXT_FLAGS, text)
    if active:
        draw_outline(painter, box, True)


def draw_outline(painter: QPainter, box: QRectF, active: bool):
    """Thin outline around a source text box."""
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if active:
        painter.setPen(QPen(ACCENT, 2))
        painter.setBrush(QColor(124, 108, 255, 40))
    else:
        painter.setPen(QPen(OUTLINE, 1.2))
    painter.drawRoundedRect(box.adjusted(-2, -2, 2, 2), 3, 3)


def draw_hover_card(painter: QPainter, box: QRectF, translated: str, original: str, bounds: QRectF):
    """HOVER style: a card with the translation and the original, beside the box."""
    pad, gap, max_w = 10, 6, 380
    t_font = _overlay_font()
    t_font.setPixelSize(15)
    o_font = _jp_font()
    o_font.setPixelSize(12)
    left = Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap

    width = min(max_w, bounds.width() - 8)
    t_need = QFontMetricsF(t_font).boundingRect(QRectF(0, 0, width - 2 * pad, 1e6), left, translated)
    o_need = QFontMetricsF(o_font).boundingRect(QRectF(0, 0, width - 2 * pad, 1e6), left, original)
    content_w = max(t_need.width(), o_need.width(), 120)
    width = min(width, content_w + 2 * pad)
    height = t_need.height() + 4 + o_need.height() + 2 * pad

    # below the box if it fits, otherwise above, then keep inside bounds
    x = box.center().x() - width / 2
    y = box.bottom() + gap
    if y + height > bounds.bottom() and box.top() - gap - height >= bounds.top():
        y = box.top() - gap - height
    card = clamp_rect(QRectF(x, y, width, height), bounds)

    path = QPainterPath()
    path.addRoundedRect(card, 8, 8)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 90))
    painter.drawPath(path.translated(0, 3))  # soft shadow
    painter.setBrush(QColor(theme.SURFACE_2))
    painter.setPen(QPen(QColor(theme.BORDER), 1))
    painter.drawPath(path)
    painter.setPen(QPen(ACCENT, 2))
    painter.drawLine(QPointF(card.left() + 8, card.top() + 1), QPointF(card.right() - 8, card.top() + 1))

    inner = card.adjusted(pad, pad, -pad, -pad)
    painter.setFont(t_font)
    painter.setPen(QColor(theme.TEXT))
    painter.drawText(QRectF(inner.left(), inner.top(), inner.width(), t_need.height()), left, translated)
    painter.setFont(o_font)
    painter.setPen(QColor(theme.MUTED))
    painter.drawText(QRectF(inner.left(), inner.top() + t_need.height() + 4, inner.width(), o_need.height()),
                     left, original)
