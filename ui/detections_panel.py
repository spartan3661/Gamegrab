"""
Side panel listing each detected piece of text: translation, original and
confidence. Selection is kept in step with the canvas.
"""
from PySide6.QtCore import QModelIndex, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QFontMetricsF, QGuiApplication, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem, QMenu,
    QStackedLayout, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget,
)

from . import theme

ROLE = Qt.ItemDataRole.UserRole
PAD = 10
GAP = 4
ITEM_SPACING = 6


class _DetectionDelegate(QStyledItemDelegate):
    """Paints each detection as a card with wrapped text."""

    def __init__(self, view: QListView):
        super().__init__(view)
        self.view = view
        self.t_font = QFont(theme.ui_font_family())
        self.t_font.setPixelSize(13)
        self.o_font = QFont(theme.jp_font_family())
        self.o_font.setPixelSize(12)
        self.c_font = QFont(theme.ui_font_family())
        self.c_font.setPixelSize(10)
        self.flags = Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap

    def _text_width(self) -> float:
        return max(40.0, self.view.viewport().width() - 2 * PAD - 44)  # room for the % badge

    def _heights(self, d):
        w = self._text_width()
        th = QFontMetricsF(self.t_font).boundingRect(QRectF(0, 0, w, 1e6), self.flags, d.translated or "—").height()
        oh = QFontMetricsF(self.o_font).boundingRect(QRectF(0, 0, w, 1e6), self.flags, d.original).height()
        return th, oh

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        d = index.data(ROLE)
        th, oh = self._heights(d)
        return QSize(self.view.viewport().width(), int(th + GAP + oh + 2 * PAD + ITEM_SPACING))

    def paint(self, painter: QPainter, option, index: QModelIndex):
        d = index.data(ROLE)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        card = QRectF(option.rect).adjusted(0.5, 0.5, -0.5, -ITEM_SPACING - 0.5)
        fill = theme.SURFACE_3 if (selected or hovered) else theme.SURFACE_2
        painter.setBrush(QColor(fill))
        painter.setPen(QPen(QColor(theme.ACCENT), 1.5) if selected else QPen(QColor(theme.BORDER), 1))
        painter.drawRoundedRect(card, 8, 8)

        th, oh = self._heights(d)
        w = self._text_width()
        x, y = card.left() + PAD, card.top() + PAD
        painter.setFont(self.t_font)
        painter.setPen(QColor(theme.TEXT))
        painter.drawText(QRectF(x, y, w, th), self.flags, d.translated or "—")
        painter.setFont(self.o_font)
        painter.setPen(QColor(theme.MUTED))
        painter.drawText(QRectF(x, y + th + GAP, w, oh), self.flags, d.original)

        # confidence badge
        pct = f"{round(d.conf * 100)}%"
        painter.setFont(self.c_font)
        badge = QRectF(card.right() - PAD - 36, card.top() + PAD, 36, 16)
        colour = theme.SUCCESS if d.conf >= 0.8 else (theme.MUTED if d.conf >= 0.5 else theme.DANGER)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.BG))
        painter.drawRoundedRect(badge, 8, 8)
        painter.setPen(QColor(colour))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, pct)
        painter.restore()


class DetectionsPanel(QFrame):
    selection_changed = Signal(int)     # -1 when nothing is selected

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("SidePanel")
        self.setMinimumWidth(240)

        title = QLabel("Translations")
        title.setObjectName("SectionTitle")
        self.count_badge = QLabel("0")
        self.count_badge.setObjectName("Badge")

        self.copy_all_button = QToolButton()
        self.copy_all_button.setObjectName("IconButton")
        self.copy_all_button.setIcon(theme.glyph_icon(theme.Glyph.COPY, theme.TEXT, 14))
        if self.copy_all_button.icon().isNull():
            self.copy_all_button.setText("Copy")
        self.copy_all_button.setToolTip("Copy all translations")
        self.copy_all_button.clicked.connect(self.copy_all)
        self.copy_all_button.setEnabled(False)

        header = QHBoxLayout()
        header.setContentsMargins(14, 12, 10, 8)
        self.count_badge.setFixedHeight(18)
        header.addWidget(title)
        header.addWidget(self.count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        header.addWidget(self.copy_all_button)

        self.list = QListWidget()
        self.list.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setUniformItemSizes(False)
        self.list.setMouseTracking(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setItemDelegate(_DetectionDelegate(self.list))
        self.list.currentRowChanged.connect(self._on_row_changed)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)

        copy_action = QAction(self.list)
        copy_action.setShortcut(QKeySequence.StandardKey.Copy)
        copy_action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        copy_action.triggered.connect(lambda: self._copy_current("translated"))
        self.list.addAction(copy_action)

        self.empty = QLabel("Translations will appear here\nafter you press Translate.")
        self.empty.setObjectName("Muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.stack = QStackedLayout()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.list)

        body = QWidget()
        body.setLayout(self.stack)
        self.stack.setContentsMargins(0, 0, 0, 0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(header)
        list_wrap = QVBoxLayout()
        list_wrap.setContentsMargins(10, 0, 6, 10)
        list_wrap.addWidget(body)
        layout.addLayout(list_wrap, 1)

    def set_detections(self, detections, empty_text: str | None = None):
        self.list.blockSignals(True)
        self.list.clear()
        for d in detections:
            item = QListWidgetItem()
            item.setData(ROLE, d)
            self.list.addItem(item)
        self.list.setCurrentRow(-1)
        self.list.blockSignals(False)

        self.count_badge.setText(str(len(detections)))
        self.copy_all_button.setEnabled(bool(detections))
        if empty_text:
            self.empty.setText(empty_text)
        self.stack.setCurrentWidget(self.list if detections else self.empty)

    def set_selected(self, index: int):
        self.list.blockSignals(True)
        self.list.setCurrentRow(index)
        if index < 0:
            self.list.clearSelection()
        else:
            self.list.scrollToItem(self.list.item(index))
        self.list.blockSignals(False)

    def _on_row_changed(self, row: int):
        self.selection_changed.emit(row)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.list.doItemsLayout()   # re-wrap text at the new width

    # ---- copying -----------------------------------------------------------
    def _detection(self, row: int):
        item = self.list.item(row)
        return item.data(ROLE) if item else None

    def _copy_current(self, field: str):
        d = self._detection(self.list.currentRow())
        if d:
            QGuiApplication.clipboard().setText(getattr(d, field))

    def copy_all(self):
        lines = [self._detection(i).translated for i in range(self.list.count())]
        QGuiApplication.clipboard().setText("\n".join(lines))

    def _context_menu(self, pos):
        item = self.list.itemAt(pos)
        if item is None:
            return
        self.list.setCurrentItem(item)
        d = item.data(ROLE)
        menu = QMenu(self)
        menu.addAction("Copy translation", lambda: QGuiApplication.clipboard().setText(d.translated))
        menu.addAction("Copy original", lambda: QGuiApplication.clipboard().setText(d.original))
        menu.addSeparator()
        menu.addAction("Copy all translations", self.copy_all)
        menu.exec(self.list.viewport().mapToGlobal(pos))
