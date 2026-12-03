"""
The capture view: draws the screen grab scaled to fit, with the translation
overlay in the selected style. Text boxes can be hovered and clicked, and a
scanning animation plays while OCR runs.
"""
import html

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from . import overlay, theme
from .overlay import OverlayStyle

MARGIN = 16
PANE_GAP = 12


class Canvas(QWidget):
    detection_clicked = Signal(int)     # index into detections, -1 for empty space

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(1, 1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._image = QImage()
        self._source_pixmap = QPixmap()
        self._scaled_cache: dict[tuple[int, int], QPixmap] = {}
        self._detections = []
        self._colors = []               # (bg, fg) per detection, for REPLACE
        self._style = OverlayStyle.BOXES
        self._hover = -1
        self._selected = -1

        self._live = False
        self._busy = False
        self._scan_phase = 0.0
        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(16)
        self._scan_timer.timeout.connect(self._advance_scan)

    # ---- state -------------------------------------------------------------
    def set_image(self, image: QImage):
        self._image = image
        self._source_pixmap = QPixmap.fromImage(image) if not image.isNull() else QPixmap()
        self._scaled_cache.clear()
        self.set_detections([])

    def set_detections(self, detections):
        self._detections = list(detections or [])
        self._selected = -1
        # keep hovering whatever is under the mouse (live mode refreshes often)
        self._hover = self._hit(QPointF(self.mapFromGlobal(QCursor.pos()))) if self.underMouse() else -1
        self._colors = []
        if self._detections and not self._image.isNull():
            arr = overlay.image_to_array(self._image)
            self._colors = [overlay.estimate_colors(arr, d.x, d.y, d.w, d.h) for d in self._detections]
        self.update()

    def set_overlay_style(self, style: OverlayStyle):
        self._style = OverlayStyle(style)
        self.update()

    def set_selected(self, index: int):
        if index != self._selected:
            self._selected = index
            self.update()

    def set_live(self, live: bool):
        self._live = live
        self.update()

    def set_busy(self, busy: bool):
        self._busy = busy
        if busy:
            self._scan_phase = 0.0
            self._scan_timer.start()
        else:
            self._scan_timer.stop()
        self.update()

    def _advance_scan(self):
        self._scan_phase = (self._scan_phase + 0.008) % 1.0
        self.update()

    # ---- geometry ----------------------------------------------------------
    def _fit(self, area: QRectF) -> QRectF:
        iw, ih = self._image.width(), self._image.height()
        scale = min(area.width() / iw, area.height() / ih)
        w, h = iw * scale, ih * scale
        return QRectF(area.center().x() - w / 2, area.center().y() - h / 2, w, h)

    def _panes(self) -> list[tuple[QRectF, str]]:
        """
        Where to draw the image, and what to draw on each copy:
        'overlay' (current style), 'original' (outlines only), 'replaced'.
        """
        if self._image.isNull():
            return []
        area = QRectF(self.rect()).adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
        if area.width() <= 0 or area.height() <= 0:
            return []
        if self._style is not OverlayStyle.SIDE_BY_SIDE or not self._detections:
            return [(self._fit(area), "overlay")]

        # split along whichever axis gives the larger image
        half_w = (area.width() - PANE_GAP) / 2
        half_h = (area.height() - PANE_GAP) / 2
        iw, ih = self._image.width(), self._image.height()
        side = min(half_w / iw, area.height() / ih)
        stacked = min(area.width() / iw, half_h / ih)
        if side >= stacked:
            a = QRectF(area.left(), area.top(), half_w, area.height())
            b = QRectF(area.left() + half_w + PANE_GAP, area.top(), half_w, area.height())
        else:
            a = QRectF(area.left(), area.top(), area.width(), half_h)
            b = QRectF(area.left(), area.top() + half_h + PANE_GAP, area.width(), half_h)
        return [(self._fit(a), "original"), (self._fit(b), "replaced")]

    def _box_rect(self, pane: QRectF, d) -> QRectF:
        s = pane.width() / self._image.width()
        return QRectF(pane.left() + d.x * s, pane.top() + d.y * s, d.w * s, d.h * s)

    def _scaled_pixmap(self, pane: QRectF) -> QPixmap:
        dpr = self.devicePixelRatioF()
        size = QSize(round(pane.width() * dpr), round(pane.height() * dpr))
        key = (size.width(), size.height())
        pm = self._scaled_cache.get(key)
        if pm is None:
            if len(self._scaled_cache) > 4:
                self._scaled_cache.clear()
            pm = self._source_pixmap.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            self._scaled_cache[key] = pm
        return pm

    def _hit(self, pos: QPointF) -> int:
        best, best_area = -1, None
        for pane, _ in self._panes():
            if not pane.contains(pos):
                continue
            for i, d in enumerate(self._detections):
                r = self._box_rect(pane, d).adjusted(-3, -3, 3, 3)
                if r.contains(pos):
                    area = r.width() * r.height()
                    if best_area is None or area < best_area:
                        best, best_area = i, area
        return best

    # ---- events ------------------------------------------------------------
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._scaled_cache.clear()

    def mouseMoveEvent(self, event):
        idx = self._hit(event.position())
        if idx != self._hover:
            self._hover = idx
            self.setCursor(Qt.CursorShape.PointingHandCursor if idx >= 0 else Qt.CursorShape.ArrowCursor)
            # outside HOVER style, a tooltip gives the translation with the original under it
            if idx >= 0 and self._style is not OverlayStyle.HOVER:
                d = self._detections[idx]
                tip = f"<b>{html.escape(d.translated)}</b>"
                if d.original and d.original != d.translated:
                    tip += f"<br><span style='color:{theme.MUTED}'>{html.escape(d.original)}</span>"
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
            else:
                QToolTip.hideText()
            self.update()

    def leaveEvent(self, event):
        if self._hover != -1:
            self._hover = -1
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self._hit(event.position())
            self.set_selected(idx)
            self.detection_clicked.emit(idx)

    # ---- painting ----------------------------------------------------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.fillRect(self.rect(), QColor(theme.BG))

        panes = self._panes()
        if not panes:
            self._paint_empty(p)
            return

        for pane, mode in panes:
            p.drawPixmap(pane.topLeft(), self._scaled_pixmap(pane))
            p.setPen(QPen(QColor(theme.BORDER), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(pane.adjusted(-0.5, -0.5, 0.5, 0.5))
            if self._detections:
                p.save()
                p.setClipRect(pane)
                self._paint_overlay(p, pane, mode)
                p.restore()
            if self._busy:
                self._paint_scan(p, pane)

        if len(panes) == 2:
            self._paint_pane_tag(p, panes[0][0], "Original")
            self._paint_pane_tag(p, panes[1][0], "Translated")
        if self._live:
            self._paint_live_tag(p, panes[-1][0])

    def _paint_overlay(self, p: QPainter, pane: QRectF, mode: str):
        style = self._style
        if mode == "original":
            for i, d in enumerate(self._detections):
                overlay.draw_outline(p, self._box_rect(pane, d), self._is_active(i))
            return
        if mode == "replaced":
            style = OverlayStyle.REPLACE

        boxes = [self._box_rect(pane, d) for d in self._detections]
        if style is OverlayStyle.BOXES:
            # draw the active label last so it sits on top
            for i in self._paint_order():
                overlay.draw_box_label(p, boxes[i], self._detections[i].translated, pane, self._is_active(i))
        elif style is OverlayStyle.REPLACE:
            for i in self._paint_order():
                bg, fg = self._colors[i]
                overlay.draw_replaced(p, boxes[i], self._detections[i].translated, pane, bg, fg,
                                      self._is_active(i))
        elif style is OverlayStyle.HOVER:
            # translations everywhere; the box under the mouse peeks at the original
            for i in self._paint_order():
                if i == self._hover:
                    overlay.draw_outline(p, boxes[i], True)
                else:
                    overlay.draw_box_label(p, boxes[i], self._detections[i].translated, pane,
                                           i == self._selected)

    def _is_active(self, i: int) -> bool:
        return i == self._hover or i == self._selected

    def _paint_order(self):
        order = [i for i in range(len(self._detections)) if not self._is_active(i)]
        for i in (self._selected, self._hover):     # hovered ends up on top
            if i >= 0:
                if i in order:
                    order.remove(i)
                order.append(i)
        return order

    def _paint_pane_tag(self, p: QPainter, pane: QRectF, text: str):
        font = QFont(theme.ui_font_family())
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        w = p.fontMetrics().horizontalAdvance(text) + 16
        tag = QRectF(pane.left() + 8, pane.top() + 8, w, 20)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(tag, 10, 10)
        p.setPen(QColor(theme.TEXT))
        p.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_live_tag(self, p: QPainter, pane: QRectF):
        font = QFont(theme.ui_font_family())
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
        p.setFont(font)
        text = "LIVE"
        w = p.fontMetrics().horizontalAdvance(text) + 30
        tag = QRectF(pane.right() - 8 - w, pane.top() + 8, w, 22)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 180))
        p.drawRoundedRect(tag, 11, 11)
        p.setBrush(QColor(theme.DANGER))
        p.drawEllipse(QPointF(tag.left() + 12, tag.center().y()), 4, 4)
        p.setPen(QColor(theme.TEXT))
        p.drawText(tag.adjusted(20, 0, -8, 0), Qt.AlignmentFlag.AlignCenter, text)

    def _paint_scan(self, p: QPainter, pane: QRectF):
        p.save()
        p.setClipRect(pane)
        p.fillRect(pane, QColor(8, 8, 12, 90))
        y = pane.top() + self._scan_phase * (pane.height() + 120) - 60
        band = QRectF(pane.left(), y - 60, pane.width(), 120)
        grad = QLinearGradient(band.topLeft(), band.bottomLeft())
        accent = QColor(theme.ACCENT)
        clear = QColor(accent)
        clear.setAlpha(0)
        mid = QColor(accent)
        mid.setAlpha(70)
        grad.setColorAt(0.0, clear)
        grad.setColorAt(0.5, mid)
        grad.setColorAt(1.0, clear)
        p.fillRect(band, grad)
        p.setPen(QPen(QColor(theme.ACCENT_HOVER), 2))
        p.drawLine(QPointF(pane.left(), y), QPointF(pane.right(), y))
        p.restore()

    def _paint_empty(self, p: QPainter):
        r = QRectF(self.rect())
        card = QRectF(0, 0, min(420, r.width() - 32), 170)
        card.moveCenter(r.center())
        p.setPen(QPen(QColor(theme.BORDER), 1.5, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(card, 14, 14)

        icon_font = theme.glyph_font(34)
        y = card.top() + 22
        if icon_font is not None:
            p.setFont(icon_font)
            p.setPen(QColor(theme.ACCENT))
            p.drawText(QRectF(card.left(), y, card.width(), 44), Qt.AlignmentFlag.AlignCenter,
                       chr(theme.Glyph.MONITOR))
        y += 52

        title = QFont(theme.ui_font_family())
        title.setPixelSize(16)
        title.setWeight(QFont.Weight.DemiBold)
        p.setFont(title)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(card.left(), y, card.width(), 24), Qt.AlignmentFlag.AlignCenter, "No capture yet")
        y += 30

        body = QFont(theme.ui_font_family())
        body.setPixelSize(13)
        p.setFont(body)
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(card.left() + 16, y, card.width() - 32, 44),
                   Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap,
                   "Pick a game window above and press Grab (Ctrl+G),\nthen Translate (Ctrl+T).")
