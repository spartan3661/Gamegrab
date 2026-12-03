"""
Background capture for live mode, plus a cheap check for whether two frames
differ enough to be worth running OCR again.
"""
import numpy as np
from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QImage

from . import tools

SIG_SIZE = (160, 90)        # frames are compared at this size
PIXEL_DELTA = 20            # grey-level change for a pixel to count as changed
CHANGED_FRACTION = 0.002    # share of changed pixels for the frame to count as new


class CaptureWorker(QObject):
    """
    Captures a window off the GUI thread (a capture can block for up to the
    DLL's timeout).

    Emits:
        captured (QImage, str): the frame and the window title it came from.
        failed (str): the window is gone or could not be captured.
    """
    captured = Signal(QImage, str)
    failed = Signal(str)

    @Slot(str)
    def capture(self, title: str):
        try:
            if title not in tools.screen_list():
                raise RuntimeError(f"Window not found: {title!r}")
            image = tools.capture_screen(title)
        except Exception as e:
            self.failed.emit(str(e))
            return
        self.captured.emit(image, title)


def frame_signature(image: QImage) -> np.ndarray:
    """A small greyscale thumbnail of the frame, for change detection."""
    small = image.scaled(*SIG_SIZE, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    small = small.convertToFormat(QImage.Format.Format_Grayscale8)
    w, h, bpl = small.width(), small.height(), small.bytesPerLine()
    buf = np.frombuffer(small.constBits(), dtype=np.uint8, count=bpl * h)
    return buf.reshape(h, bpl)[:, :w].astype(np.int16)


def frames_differ(a: np.ndarray | None, b: np.ndarray | None) -> bool:
    if a is None or b is None or a.shape != b.shape:
        return True
    changed = np.abs(a - b) > PIXEL_DELTA
    return changed.mean() > CHANGED_FRACTION
