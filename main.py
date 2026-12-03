from PySide6.QtWidgets import QApplication, QMainWindow
from ui.home import Monitor
import sys


def main():
    app = QApplication(sys.argv)

    window = QMainWindow()
    window.setWindowTitle("OCR")
    window.resize(600, 600)
    monitor = Monitor()

    # stop the OCR worker thread cleanly on exit
    app.aboutToQuit.connect(monitor.shutdown)

    window.setCentralWidget(monitor)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
