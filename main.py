from PySide6.QtWidgets import QApplication
from ui.home import MainWindow
from ui.theme import apply_theme
import sys


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Gamegrab")
    apply_theme(app)

    window = MainWindow()

    # stop the OCR worker thread cleanly on exit
    app.aboutToQuit.connect(window.shutdown)

    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
