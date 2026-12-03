from PySide6.QtWidgets import QWidget, QPushButton, QVBoxLayout, QComboBox, QMessageBox, QHBoxLayout, QLabel, QSizePolicy
from PySide6.QtGui import QPixmap, QResizeEvent, QImage
from PySide6.QtCore import Qt, QThread, Signal
from utils.ocr import OCRWorker
from utils import tools
from .settings_dialog import SettingsDialog

class Monitor(QWidget):
    """
    Main GUI class
    """
    start_OCR_signal = Signal(QImage)

    def __init__(self):
        """
        Initialize the main display
        """
        super().__init__()

        self.original_image = QImage()  # last screen grab
        self.ocr_image = QImage()       # last screen grab with translation overlay

        self.ocr_running = False
        self._ocr_source = None         # the grab the current OCR run was started on

        self.createWorkers()
        self.screen_menu = QComboBox()
        self.refresh_screens()
        self.main_layout = self.createLayouts()
        self.setLayout(self.main_layout)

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
        Stop the OCR worker thread. Connected to QApplication.aboutToQuit in
        main.py, since closeEvent is never delivered to a central widget.
        """
        self.ocr_thread.quit()
        self.ocr_thread.wait()
        self.ocr_worker.deleteLater()
        self.ocr_thread.deleteLater()

    def screen_grab(self):
        """
        Take a screenshot of the selected window and display it
        """
        selected_title = self.screen_menu.currentText()

        if selected_title not in tools.screen_list():
            QMessageBox.warning(self, "Warning", "Application Not Found or is Not in Borderless Window Mode!")
            self.refresh_screens()
            QMessageBox.information(self, "Window List Refreshed", "Please select an available application window.")
            return

        try:
            image = tools.capture_screen(selected_title)
        except RuntimeError as e:
            QMessageBox.warning(self, "Warning", f"Could Not Capture Window!\n\n{e}")
            return

        self.original_image = image
        self.ocr_image = QImage()   # old overlay no longer matches the new grab
        self.rescale_pixmap()

        # OCR becomes available once there is an image, but not mid-run
        if not self.ocr_running:
            self.ocr_button.setEnabled(True)

    def current_image(self) -> QImage:
        """
        The image that should be on screen: the OCR overlay if there is one,
        otherwise the raw screen grab
        """
        return self.ocr_image if not self.ocr_image.isNull() else self.original_image

    def rescale_pixmap(self):
        image = self.current_image()
        if image.isNull():
            return
        target = self.display_label.contentsRect().size()  # new layouted size
        if target.width() <= 0 or target.height() <= 0:
            return
        pm = QPixmap.fromImage(image)
        self.display_label.setPixmap(pm.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        ))

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        self.rescale_pixmap()

    def createLayouts(self):
        """
        Create layouts, buttons and image display
        """

        take_screenshot_button = QPushButton()
        take_screenshot_button.setText("Screen grab")
        take_screenshot_button.clicked.connect(self.screen_grab)

        refresh_button = QPushButton()
        refresh_button.setText("Refresh")
        refresh_button.clicked.connect(self.refresh_screens)

        self.ocr_button = QPushButton()
        self.ocr_button.setText("OCR")

        self.ocr_button.clicked.connect(self.run_OCR_button_clicked)
        self.ocr_button.setEnabled(False)
        self.ocr_button.setToolTip("Capture a screen first to enable OCR!")

        self.settings_button = QPushButton("Settings")
        self.settings_button.clicked.connect(self.open_settings)

        button_layout = QHBoxLayout()
        button_layout.addWidget(self.screen_menu, stretch=2)
        button_layout.addWidget(take_screenshot_button, stretch=2)
        button_layout.addWidget(refresh_button, stretch=1)
        button_layout.addWidget(self.ocr_button, stretch=1)
        button_layout.addWidget(self.settings_button, stretch=0)

        self.display_label = QLabel()
        self.display_label.setMinimumSize(1, 1)
        self.display_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.display_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.display_label.setStyleSheet("background-color: #2E2E2E;")

        main_layout = QVBoxLayout()
        main_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        main_layout.addLayout(button_layout)
        main_layout.addWidget(self.display_label, stretch=1)

        return main_layout

    def open_settings(self):
        dlg = SettingsDialog(self)
        dlg.exec()

    def refresh_screens(self):
        """
        Refresh and display newly detected windows
        """
        self.screen_menu.clear()
        for title in tools.screen_list():
            if title.strip():
                self.screen_menu.addItem(title)

    def run_OCR_button_clicked(self):
        """
        Run OCR
        """
        if self.ocr_running or self.original_image.isNull():
            return
        self.ocr_button.setEnabled(False)       # prevent multiple concurrent triggers
        self.ocr_running = True
        self._ocr_source = self.original_image
        self.start_OCR_signal.emit(self.original_image)

    def process_OCR(self, out_image):
        """
        Display the annotated image received from OCRWorker
        """
        if self._ocr_source is not self.original_image:
            return  # a new screen grab happened mid-run; this result is stale
        self.ocr_image = out_image
        self.rescale_pixmap()

    def on_OCR_error(self, message):
        QMessageBox.warning(self, "OCR", message)

    def on_OCR_finished(self):
        """
        Runs after every OCR attempt, successful or not
        """
        self.ocr_running = False
        self.ocr_button.setEnabled(True)
