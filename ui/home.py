import time

from PySide6.QtCore import QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QImage, QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QPushButton, QSizePolicy, QSplitter, QToolButton, QVBoxLayout, QWidget,
)

from utils import tools
from utils.live_capture import CaptureWorker, frame_signature, frames_differ
from utils.ocr import OCRWorker
from . import theme
from .canvas import Canvas
from .detections_panel import DetectionsPanel
from .overlay import OverlayStyle
from .settings_dialog import SettingsDialog

APP_NAME = "Gamegrab"
DEFAULT_LIVE_DELAY = 2.0    # seconds between the end of one live cycle and the next capture


class MainWindow(QMainWindow):
    """
    Main GUI: a top bar (window picker, grab, translate, live mode, overlay
    style, settings), the capture canvas, a translations panel and a status bar.

    Live mode repeats: capture -> (if the frame changed) OCR + translate ->
    wait the chosen delay -> capture again. The previous frame and its overlay
    stay on screen until the new frame's results are ready, then both swap in.
    """
    start_OCR_signal = Signal(QImage)
    request_capture = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(theme.glyph_icon(theme.Glyph.TRANSLATE, theme.ACCENT, 32))
        self.settings = QSettings(APP_NAME, APP_NAME)

        self.original_image = QImage()  # frame on screen
        self.detections = []            # OCR results for original_image (list[Detection])

        self.ocr_running = False
        self._ocr_source = None         # the frame the current OCR run was started on
        self._ocr_auto = False          # current run was started by live mode
        self._ocr_gen = 0               # _display_gen when the current run started
        self._ocr_started = 0.0
        self._run_error = ""            # error reported during the current run, if any
        self._display_gen = 0           # bumped by every manual grab

        # live mode
        self.live = False
        self._live_capturing = False
        self._live_title = ""
        self._live_sig = None           # signature of the last frame live mode translated
        self._pending_sig = None        # signature of the frame being translated now
        self._live_timer = QTimer(self)
        self._live_timer.setSingleShot(True)
        self._live_timer.timeout.connect(self._live_tick)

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
        Create persistent worker threads for OCR and live capture
        """
        self.ocr_worker = OCRWorker()
        self.ocr_thread = QThread()
        self.ocr_worker.moveToThread(self.ocr_thread)
        self.start_OCR_signal.connect(self.ocr_worker.run_OCR)
        self.ocr_worker.result_ready.connect(self.process_OCR)
        self.ocr_worker.error.connect(self.on_OCR_error)
        self.ocr_worker.finished.connect(self.on_OCR_finished)
        self.ocr_thread.start()

        self.capture_worker = CaptureWorker()
        self.capture_thread = QThread()
        self.capture_worker.moveToThread(self.capture_thread)
        self.request_capture.connect(self.capture_worker.capture)
        self.capture_worker.captured.connect(self.on_live_captured)
        self.capture_worker.failed.connect(self.on_live_capture_failed)
        self.capture_thread.start()

    def shutdown(self):
        """
        Stop the worker threads. Connected to QApplication.aboutToQuit in main.py.
        """
        self.live = False
        self._live_timer.stop()
        self.save_settings()
        for worker, thread in ((self.ocr_worker, self.ocr_thread), (self.capture_worker, self.capture_thread)):
            thread.quit()
            thread.wait()
            worker.deleteLater()
            thread.deleteLater()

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
        self.screen_menu.setMinimumWidth(180)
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

        # live mode: toggle + delay
        live_frame = QFrame()
        live_frame.setObjectName("SegmentGroup")
        live_layout = QHBoxLayout(live_frame)
        live_layout.setContentsMargins(3, 3, 6, 3)
        live_layout.setSpacing(4)
        self.live_button = QPushButton("●  Live")
        self.live_button.setObjectName("LiveToggle")
        self.live_button.setCheckable(True)
        self.live_button.setShortcut(QKeySequence("Ctrl+L"))
        self.live_button.setToolTip("Keep capturing and translating the selected window (Ctrl+L)")
        self.live_button.toggled.connect(self.set_live)
        self.live_delay = QDoubleSpinBox()
        self.live_delay.setObjectName("LiveDelay")
        self.live_delay.setRange(0.5, 60.0)
        self.live_delay.setSingleStep(0.5)
        self.live_delay.setDecimals(1)
        self.live_delay.setPrefix("every ")
        self.live_delay.setSuffix(" s")
        self.live_delay.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.live_delay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.live_delay.setFixedWidth(84)
        self.live_delay.setValue(DEFAULT_LIVE_DELAY)
        self.live_delay.setToolTip("Delay between live captures, counted from when the last translation "
                                   "finished. Type a value or scroll to change it.")
        self.live_delay.valueChanged.connect(lambda v: self.settings.setValue("live_delay", v))
        live_layout.addWidget(self.live_button)
        live_layout.addWidget(self.live_delay)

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
        bar.addWidget(live_frame)
        bar.addSpacing(8)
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
            self.resize(1280, 780)
        splitter = self.settings.value("splitter")
        if splitter is not None:
            self.splitter.restoreState(splitter)
        try:
            style = OverlayStyle(self.settings.value("overlay_style", OverlayStyle.BOXES.value))
        except ValueError:
            style = OverlayStyle.BOXES
        self._style_buttons[style].setChecked(True)
        self.set_overlay_style(style)
        try:
            self.live_delay.setValue(float(self.settings.value("live_delay", DEFAULT_LIVE_DELAY)))
        except (TypeError, ValueError):
            pass
        last = self.settings.value("last_window", "")
        if last:
            i = self.screen_menu.findText(last)
            if i >= 0:
                self.screen_menu.setCurrentIndex(i)

    def save_settings(self):
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("splitter", self.splitter.saveState())
        self.settings.setValue("last_window", self.screen_menu.currentText())
        self.settings.setValue("live_delay", self.live_delay.value())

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

    def _show_frame(self, image: QImage):
        self.original_image = image
        self.canvas.set_image(image)
        self.capture_info.setText(f"{image.width()} × {image.height()}")

    # ---- manual capture ----------------------------------------------------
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

        self._display_gen += 1          # any live run in flight is now stale
        self._live_sig = None           # make live mode treat its next frame as new
        self.detections = []            # old overlay no longer matches the new grab
        self._show_frame(image)
        self.panel.set_detections([], "Press Translate (Ctrl+T)\nto read the text in this capture.")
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

    # ---- live mode ---------------------------------------------------------
    def set_live(self, on: bool):
        if on == self.live:
            return
        if on:
            title = self.screen_menu.currentText()
            if not title:
                self.live_button.setChecked(False)
                self.notify("Pick a window before starting live mode.", "error", 5000)
                return
            self.live = True
            self._live_title = title
            self._live_sig = None
            self.screen_menu.setEnabled(False)  # switching windows mid-run would be confusing
            self.canvas.set_live(True)
            self.notify(f"Live: watching “{title}”…", "busy")
            self._live_tick()
        else:
            self.live = False
            self._live_timer.stop()
            self.screen_menu.setEnabled(True)
            self.canvas.set_live(False)
            if self.live_button.isChecked():
                self.live_button.setChecked(False)
            self.notify("Live mode stopped.", "info", 4000)

    def _schedule_live(self):
        if self.live:
            self._live_timer.start(int(self.live_delay.value() * 1000))

    def _live_tick(self):
        if not self.live or self._live_capturing:
            return
        if self.ocr_running:
            self._schedule_live()       # a manual run is in progress; try again later
            return
        self._live_capturing = True
        self.request_capture.emit(self._live_title)

    def on_live_captured(self, image: QImage, title: str):
        self._live_capturing = False
        if not self.live:
            return
        if self.ocr_running:            # a manual run started while we were capturing
            self._schedule_live()
            return
        sig = frame_signature(image)
        if not frames_differ(sig, self._live_sig):
            self.notify(f"Live: no change · next check in {self.live_delay.value():g}s", "busy")
            self._schedule_live()
            return
        self._pending_sig = sig
        self._start_ocr(image, auto=True)

    def on_live_capture_failed(self, message: str):
        self._live_capturing = False
        if not self.live:
            return
        self.set_live(False)
        self.refresh_screens()
        self.notify("Live mode stopped: could not capture the window. Is it closed or minimised?",
                    "error", 0, message)

    # ---- OCR ---------------------------------------------------------------
    def run_OCR_button_clicked(self):
        """
        Run OCR on the frame on screen
        """
        if self.ocr_running or self.original_image.isNull():
            return
        self._start_ocr(self.original_image, auto=False)

    def _start_ocr(self, image: QImage, auto: bool):
        self.ocr_running = True
        self._ocr_source = image
        self._ocr_auto = auto
        self._ocr_gen = self._display_gen
        self._ocr_started = time.perf_counter()
        self._run_error = ""
        if not auto:
            # live runs stay quiet: no button changes or scan animation every cycle
            self.ocr_button.setEnabled(False)   # prevent multiple concurrent triggers
            self.ocr_button.setText("Translating…")
            self.canvas.set_busy(True)
            self.notify("Reading text…", "busy")
        self.start_OCR_signal.emit(image)

    def process_OCR(self, detections):
        """
        Display the text detections received from OCRWorker
        """
        if self._ocr_auto:
            if self._ocr_gen != self._display_gen or not self.live:
                return  # a manual grab happened mid-run, or live mode was stopped
            # swap in the new frame and its overlay together, so nothing flickers
            self._show_frame(self._ocr_source)
            if not self._run_error:     # retry a frame whose translation failed
                self._live_sig = self._pending_sig
            self.ocr_button.setEnabled(True)
        elif self._ocr_source is not self.original_image:
            return  # a new screen grab happened mid-run; this result is stale

        self.detections = detections
        self.canvas.set_detections(detections)
        self.panel.set_detections(detections, "No text found in this capture.")
        elapsed = time.perf_counter() - self._ocr_started
        n = len(detections)
        boxes = f"{n} text {'box' if n == 1 else 'boxes'}"
        prefix = "Live: " if self._ocr_auto else ""
        if self._run_error:
            # translation failed but OCR worked: keep the error visible
            self.notify(f"{prefix}Found {boxes}, but translation failed (showing original text).",
                        "error", 0, self._run_error)
        elif self._ocr_auto:
            self.notify(f"Live: translated {boxes} in {elapsed:.1f}s · next capture in "
                        f"{self.live_delay.value():g}s", "busy")
        elif detections:
            self.notify(f"Translated {boxes} in {elapsed:.1f}s.", "success", 6000)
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
        self._schedule_live()           # the delay counts from the end of each run

    def on_canvas_clicked(self, index: int):
        self.panel.set_selected(index)
