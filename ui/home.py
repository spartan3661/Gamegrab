import time

from PySide6.QtCore import QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QImage, QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QSizePolicy, QSplitter, QToolButton, QVBoxLayout, QWidget,
)

from utils import tools
from utils.ocr import OCRWorker
from . import theme
from .canvas import Canvas
from .detections_panel import DetectionsPanel
from .overlay import OverlayStyle
from .settings_dialog import SettingsDialog

APP_NAME = "Gamegrab"


class MainWindow(QMainWindow):
    """
    Main GUI: a top bar (window picker, grab, translate, overlay style,
    settings), the capture canvas, a translations panel and a status bar.
    """
    start_OCR_signal = Signal(QImage)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(theme.glyph_icon(theme.Glyph.TRANSLATE, theme.ACCENT, 32))
        self.settings = QSettings(APP_NAME, APP_NAME)

        self.original_image = QImage()  # last screen grab
        self.detections = []            # OCR results for original_image (list[Detection])

        self.ocr_running = False
        self._ocr_source = None         # the grab the current OCR run was started on
        self._ocr_started = 0.0
        self._run_error = ""            # error reported during the current run, if any

        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(lambda: self.notify("Ready"))

        self.createWorkers()
        self.createLayouts()
        self.refresh_screens()
        self.restore_settings()
        self.notify("Ready")

    # ---- workers -----------------------------------------------------------
    def createWorkers(self):
        """
        Create persistent worker thread running OCR
        """
        self.ocr_worker = OCRWorker()
        self.ocr_thread = QThread()

        self.ocr_worker.moveToThread(self.ocr_thread)

        self.start_OCR_signal.connect(self.ocr_worker.run_OCR)
        self.ocr_worker.result_ready.connect(self.process_OCR)
        self.ocr_worker.error.connect(self.on_OCR_error)
        self.ocr_worker.finished.connect(self.on_OCR_finished)

        self.ocr_thread.start()

    def shutdown(self):
        """
        Stop the OCR worker thread. Connected to QApplication.aboutToQuit in main.py.
        """
        self.save_settings()
        self.ocr_thread.quit()
        self.ocr_thread.wait()
        self.ocr_worker.deleteLater()
        self.ocr_thread.deleteLater()

    # ---- layout ------------------------------------------------------------
    def createLayouts(self):
        """
        Create the top bar, canvas, translations panel and status bar
        """
        # top bar ---------------------------------------------------------
        wordmark = QLabel(f"Game<span style='color:{theme.ACCENT}'>grab</span>")
        wordmark.setObjectName("Wordmark")
        wordmark.setTextFormat(Qt.TextFormat.RichText)

        self.screen_menu = QComboBox()
        self.screen_menu.setMinimumWidth(220)
        self.screen_menu.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.screen_menu.setToolTip("Game window to capture")
        self.screen_menu.setPlaceholderText("Select a window…")

        refresh_button = QToolButton()
        refresh_button.setObjectName("IconButton")
        refresh_button.setIcon(theme.glyph_icon(theme.Glyph.REFRESH))
        if refresh_button.icon().isNull():
            refresh_button.setText("Refresh")
        refresh_button.setToolTip("Refresh window list (F5)")
        refresh_button.setShortcut(QKeySequence("F5"))
        refresh_button.clicked.connect(self.refresh_screens)

        grab_button = QPushButton("Grab")
        grab_button.setIcon(theme.glyph_icon(theme.Glyph.CAMERA))
        grab_button.setToolTip("Capture the selected window (Ctrl+G)")
        grab_button.setShortcut(QKeySequence("Ctrl+G"))
        grab_button.clicked.connect(self.screen_grab)

        self.ocr_button = QPushButton("Translate")
        self.ocr_button.setObjectName("Primary")
        self.ocr_button.setIcon(theme.glyph_icon(theme.Glyph.TRANSLATE, "#ffffff"))
        self.ocr_button.setShortcut(QKeySequence("Ctrl+T"))
        self.ocr_button.clicked.connect(self.run_OCR_button_clicked)
        self.ocr_button.setEnabled(False)
        self.ocr_button.setToolTip("Capture a window first to enable OCR")

        # overlay style segmented control
        segment_frame = QFrame()
        segment_frame.setObjectName("SegmentGroup")
        segment_layout = QHBoxLayout(segment_frame)
        segment_layout.setContentsMargins(3, 3, 3, 3)
        segment_layout.setSpacing(2)
        self.style_group = QButtonGroup(self)
        self.style_group.setExclusive(True)
        self._style_buttons = {}
        for n, style in enumerate(OverlayStyle, start=1):
            b = QPushButton(style.label)
            b.setObjectName("Segment")
            b.setCheckable(True)
            b.setShortcut(QKeySequence(f"Ctrl+{n}"))
            b.setToolTip(f"{style.description} (Ctrl+{n})")
            b.toggled.connect(lambda checked, s=style: checked and self.set_overlay_style(s))
            self.style_group.addButton(b)
            segment_layout.addWidget(b)
            self._style_buttons[style] = b

        settings_button = QToolButton()
        settings_button.setObjectName("IconButton")
        settings_button.setIcon(theme.glyph_icon(theme.Glyph.SETTINGS))
        if settings_button.icon().isNull():
            settings_button.setText("Settings")
        settings_button.setToolTip("Translation settings")
        settings_button.clicked.connect(self.open_settings)

        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        bar = QHBoxLayout(top_bar)
        bar.setContentsMargins(14, 10, 14, 10)
        bar.setSpacing(8)
        bar.addWidget(wordmark)
        bar.addSpacing(6)
        bar.addWidget(self.screen_menu, 1)
        bar.addWidget(refresh_button)
        bar.addWidget(grab_button)
        bar.addWidget(self.ocr_button)
        bar.addSpacing(12)
        bar.addWidget(segment_frame)
        bar.addWidget(settings_button)

        # canvas + translations panel --------------------------------------
        self.canvas = Canvas()
        self.canvas.detection_clicked.connect(self.on_canvas_clicked)

        self.panel = DetectionsPanel()
        self.panel.selection_changed.connect(self.canvas.set_selected)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(1)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.canvas)
        self.splitter.addWidget(self.panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes([900, 320])

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(top_bar)
        layout.addWidget(self.splitter, 1)
        self.setCentralWidget(central)

        # status bar --------------------------------------------------------
        self.status_label = QLabel()
        self.status_label.setObjectName("Status")
        self.statusBar().addWidget(self.status_label, 1)
        self.statusBar().setSizeGripEnabled(False)
        self.capture_info = QLabel()
        self.capture_info.setObjectName("Muted")
        self.statusBar().addPermanentWidget(self.capture_info)
        device = str(getattr(self.ocr_worker.reader, "device", "")).lower()
        engine = QLabel("EasyOCR · GPU" if device.startswith("cuda") else "EasyOCR · CPU")
        engine.setObjectName("Muted")
        self.statusBar().addPermanentWidget(engine)

    # ---- settings ----------------------------------------------------------
    def restore_settings(self):
        geometry = self.settings.value("geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        else:
            self.resize(1200, 760)
        splitter = self.settings.value("splitter")
        if splitter is not None:
            self.splitter.restoreState(splitter)
        try:
            style = OverlayStyle(self.settings.value("overlay_style", OverlayStyle.BOXES.value))
        except ValueError:
            style = OverlayStyle.BOXES
        self._style_buttons[style].setChecked(True)
        self.set_overlay_style(style)
        last = self.settings.value("last_window", "")
        if last:
            i = self.screen_menu.findText(last)
            if i >= 0:
                self.screen_menu.setCurrentIndex(i)

    def save_settings(self):
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("splitter", self.splitter.saveState())
        self.settings.setValue("last_window", self.screen_menu.currentText())

    def set_overlay_style(self, style: OverlayStyle):
        self.canvas.set_overlay_style(style)
        self.settings.setValue("overlay_style", style.value)

    # ---- status ------------------------------------------------------------
    def notify(self, text: str, kind: str = "info", timeout_ms: int = 0, detail: str = ""):
        """Show a message in the status bar; kind is info, success, error or busy."""
        self.status_label.setText(text)
        self.status_label.setToolTip(detail or text)
        self.status_label.setProperty("kind", kind)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self._status_timer.stop()
        if timeout_ms:
            self._status_timer.start(timeout_ms)

    # ---- actions -----------------------------------------------------------
    def screen_grab(self):
        """
        Take a screenshot of the selected window and display it
        """
        selected_title = self.screen_menu.currentText()
        if not selected_title:
            self.notify("Pick a window to capture first.", "error", 5000)
            return

        if selected_title not in tools.screen_list():
            self.refresh_screens()
            self.notify(f"“{selected_title}” is gone. The window list was refreshed; pick another window.",
                        "error", 8000)
            return

        try:
            image = tools.capture_screen(selected_title)
        except RuntimeError as e:
            self.notify("Could not capture that window. Is it minimised?", "error", 8000, str(e))
            return

        self.original_image = image
        self.detections = []            # old overlay no longer matches the new grab
        self.canvas.set_image(image)
        self.panel.set_detections([], "Press Translate (Ctrl+T)\nto read the text in this capture.")
        self.capture_info.setText(f"{image.width()} × {image.height()}")
        self.notify(f"Captured “{selected_title}”.", "success", 4000)

        # OCR becomes available once there is an image, but not mid-run
        if not self.ocr_running:
            self.ocr_button.setEnabled(True)
            self.ocr_button.setToolTip("Read and translate the text in this capture (Ctrl+T)")

    def open_settings(self):
        dlg = SettingsDialog(self)
        dlg.exec()

    def refresh_screens(self):
        """
        Refresh the window list, keeping the current selection if it still exists
        """
        current = self.screen_menu.currentText()
        own = self.windowTitle()
        self.screen_menu.blockSignals(True)
        self.screen_menu.clear()
        for title in tools.screen_list():
            if title.strip() and title != own:
                self.screen_menu.addItem(title)
        i = self.screen_menu.findText(current) if current else -1
        self.screen_menu.setCurrentIndex(i if i >= 0 else (0 if self.screen_menu.count() else -1))
        self.screen_menu.blockSignals(False)

    def run_OCR_button_clicked(self):
        """
        Run OCR
        """
        if self.ocr_running or self.original_image.isNull():
            return
        self.ocr_button.setEnabled(False)       # prevent multiple concurrent triggers
        self.ocr_button.setText("Translating…")
        self.ocr_running = True
        self._ocr_source = self.original_image
        self._ocr_started = time.perf_counter()
        self._run_error = ""
        self.canvas.set_busy(True)
        self.notify("Reading text…", "busy")
        self.start_OCR_signal.emit(self.original_image)

    def process_OCR(self, detections):
        """
        Display the text detections received from OCRWorker
        """
        if self._ocr_source is not self.original_image:
            return  # a new screen grab happened mid-run; this result is stale
        self.detections = detections
        self.canvas.set_detections(detections)
        self.panel.set_detections(detections, "No text found in this capture.")
        elapsed = time.perf_counter() - self._ocr_started
        if self._run_error:
            # translation failed but OCR worked: keep the error visible
            self.notify(f"Found {len(detections)} text boxes, but translation failed (showing original text).",
                        "error", 0, self._run_error)
        elif detections:
            n = len(detections)
            self.notify(f"Translated {n} text {'box' if n == 1 else 'boxes'} in {elapsed:.1f}s.", "success", 6000)
        else:
            self.notify("No text detected.", "info", 6000)

    def on_OCR_error(self, message):
        self._run_error = message
        first_line = message.strip().splitlines()[0] if message.strip() else "OCR failed."
        self.notify(first_line, "error", 0, message)

    def on_OCR_finished(self):
        """
        Runs after every OCR attempt, successful or not
        """
        self.ocr_running = False
        self.canvas.set_busy(False)
        self.ocr_button.setText("Translate")
        self.ocr_button.setEnabled(not self.original_image.isNull())

    def on_canvas_clicked(self, index: int):
        self.panel.set_selected(index)
