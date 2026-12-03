"""
Renders a screen grab scaled to the display, with translated text drawn on top.

The overlay is drawn after scaling, at display resolution, so translated text
stays crisp and readable no matter how large the source capture is. Scaling
accounts for the screen's device pixel ratio so the image is sharp on high-DPI
displays.
"""
from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QPainter, QPen, QPixmap

MIN_FONT_PX = 13        # never shrink text below this; grow the box instead
MAX_FONT_PX = 24
PADDING = 3
CORNER_RADIUS = 4
MIN_GROWN_WIDTH = 160   # width a box may expand to when its text won't fit

BOX_FILL = QColor(12, 12, 16, 215)
BOX_BORDER = QColor(255, 255, 255, 40)
TEXT_COLOR = QColor(245, 245, 245)

TEXT_FLAGS = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap

_PREFERRED_FAMILIES = ["Segoe UI", "Noto Sans", "Arial"]
_font_family = None


def _overlay_font_family() -> str:
    global _font_family
    if _font_family is None:
        available = set(QFontDatabase.families())
        _font_family = next((f for f in _PREFERRED_FAMILIES if f in available), QFont().family())
    return _font_family


def render_view(image: QImage, detections, target: QSize, dpr: float) -> QPixmap:
    """
    Scale image to fit target (logical pixels) at the given device pixel ratio,
    then draw detections (list[utils.ocr.Detection], may be empty/None) on it.
    """
    device_target = QSize(round(target.width() * dpr), round(target.height() * dpr))
    pixmap = QPixmap.fromImage(image).scaled(
        device_target,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    pixmap.setDevicePixelRatio(dpr)

    if detections:
        # painter works in logical pixels; Qt renders at full device resolution
        canvas = QRectF(0, 0, pixmap.width() / dpr, pixmap.height() / dpr)
        scale = canvas.width() / image.width()
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        for d in detections:
            box = QRectF(d.x * scale, d.y * scale, d.w * scale, d.h * scale)
            _draw_label(painter, box, d.translated, canvas)
        painter.end()

    return pixmap


def _text_size(font: QFont, text: str, width: float) -> QRectF:
    return QFontMetricsF(font).boundingRect(QRectF(0, 0, max(width, 1.0), 1e6), TEXT_FLAGS, text)


def _draw_label(painter: QPainter, box: QRectF, text: str, canvas: QRectF):
    if not text:
        return

    font = QFont(_overlay_font_family())

    # start near the height of the source text, shrink until it fits (wrapping)
    inner_w = box.width() - 2 * PADDING
    inner_h = box.height() - 2 * PADDING
    start_px = int(max(MIN_FONT_PX, min(MAX_FONT_PX, box.height() * 0.75)))
    fits = False
    for px in range(start_px, MIN_FONT_PX - 1, -1):
        font.setPixelSize(px)
        need = _text_size(font, text, inner_w)
        if need.width() <= inner_w and need.height() <= inner_h:
            fits = True
            break

    if not fits:
        # text is unreadable at the original box size: grow the box around its centre,
        # widening only as far as the text needs (up to MIN_GROWN_WIDTH) before wrapping
        one_line = QFontMetricsF(font).horizontalAdvance(text) + 2 * PADDING + 1
        width = max(box.width(), min(one_line, MIN_GROWN_WIDTH))
        width = min(width, canvas.width())
        need = _text_size(font, text, width - 2 * PADDING)
        width = min(max(width, need.width() + 2 * PADDING), canvas.width())
        height = min(need.height() + 2 * PADDING, canvas.height())
        centre = box.center()
        box = QRectF(centre.x() - width / 2, centre.y() - height / 2, width, height)
        # keep it on screen
        box.moveLeft(min(max(box.left(), canvas.left()), canvas.right() - box.width()))
        box.moveTop(min(max(box.top(), canvas.top()), canvas.bottom() - box.height()))

    painter.setPen(QPen(BOX_BORDER, 1))
    painter.setBrush(BOX_FILL)
    painter.drawRoundedRect(box, CORNER_RADIUS, CORNER_RADIUS)

    painter.setFont(font)
    painter.setPen(TEXT_COLOR)
    painter.drawText(box.adjusted(PADDING, PADDING, -PADDING, -PADDING), TEXT_FLAGS, text)
