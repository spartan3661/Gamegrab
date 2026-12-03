import easyocr
from dataclasses import dataclass
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QImage
from .translator import DeepLTranslator
import cv2
import torch
import numpy as np


@dataclass
class Detection:
    """
    One piece of detected text, in source-image pixel coordinates
    """
    x: int
    y: int
    w: int
    h: int
    original: str
    translated: str
    conf: float


class OCRWorker(QObject):
    """
    Persistent worker that runs EasyOCR + translation on a received QImage.
    Drawing is left to the GUI so the overlay can be rendered at display size.

    Emits:
        result_ready (list[Detection]): Detected text boxes and their translations.
        error (str): A problem occurred (OCR failed, or translation failed and
            the original text is used instead).
        finished (): Emitted when a run ends, whether it succeeded or failed.
    """
    finished = Signal()
    result_ready = Signal(list)
    error = Signal(str)

    def __init__(self):
        """
        Initialize the OCRWorker and load EasyOCR model
        OCR model initialized once for performance
        """
        super().__init__()
        if torch.cuda.is_available():
            self.reader = easyocr.Reader(['ja','en'], gpu=True)
        else:
            self.reader = easyocr.Reader(['ja','en'])
        self.translator = DeepLTranslator()

    @staticmethod
    def to_detections(merged, translated_texts):
        """
        Convert EasyOCR results (4-point polygons) into axis-aligned Detections
        """
        detections = []
        for (box, text, conf), translated in zip(merged, translated_texts):
            xs = [int(p[0]) for p in box]
            ys = [int(p[1]) for p in box]
            x, y = min(xs), min(ys)
            detections.append(Detection(
                x=x, y=y, w=max(xs) - x, h=max(ys) - y,
                original=text, translated=translated, conf=float(conf),
            ))
        return detections

    def run(self, image):
        result = self.reader.readtext(image, decoder='greedy', 
                                    text_threshold = 0.5, 
                                    batch_size=16,
                                    detail=1)
        return result
    
    def iou(self, box1, box2):
        x1_min, y1_min = min(p[0] for p in box1), min(p[1] for p in box1)
        x1_max, y1_max = max(p[0] for p in box1), max(p[1] for p in box1)
        x2_min, y2_min = min(p[0] for p in box2), min(p[1] for p in box2)
        x2_max, y2_max = max(p[0] for p in box2), max(p[1] for p in box2)

        inter_w = max(0, min(x1_max, x2_max) - max(x1_min, x2_min))
        inter_h = max(0, min(y1_max, y2_max) - max(y1_min, y2_min))
        inter = inter_w * inter_h
        area1 = (x1_max - x1_min) * (y1_max - y1_min)
        area2 = (x2_max - x2_min) * (y2_max - y2_min)
        union = area1 + area2 - inter
        return inter / union if union > 0 else 0

    def merge_best_bbox(self, first_result, second_result):
        CONF_FLOOR = 0.4
        merged=[]
        filtered_original_result = [(box, txt, conf) for (box, txt, conf) in first_result if conf >= CONF_FLOOR]
        filtered_grey_result = [(box, txt, conf) for (box, txt, conf) in second_result if conf >= CONF_FLOOR]

        for candidate in filtered_original_result + filtered_grey_result:
            box, txt, conf = candidate
            keep = True
            for i, (m_box, m_txt, m_conf) in enumerate(merged):
                if self.iou(box, m_box) > 0.5:
                    if conf > m_conf:
                        merged[i] = candidate
                    keep = False
                    break
            if keep:
                merged.append(candidate)
        return merged
    
    @Slot(QImage)
    def run_OCR(self, received_image: QImage):
        """
        Perform OCR on a received QImage and emit the detected text.
        Always emits finished, and emits error instead of raising, so the GUI
        is never left waiting on a run that died in this thread.
        """
        try:
            self._run_OCR(received_image)
        except Exception as e:
            self.error.emit(f"OCR failed: {e}")
        finally:
            self.finished.emit()

    def _run_OCR(self, received_image: QImage):
        # convert QImage to a format suitable for OCR
        qimage = received_image.convertToFormat(QImage.Format.Format_RGBA8888)

        # convert to NumPy array for EasyOCR
        width = qimage.width()
        height = qimage.height()
        ptr = qimage.bits()
        image_arr = np.asarray(ptr, dtype=np.uint8).reshape((height, width, 4))

        ocr_image = cv2.cvtColor(image_arr, cv2.COLOR_RGBA2BGR)
        grey_image_1_channel = cv2.cvtColor(image_arr, cv2.COLOR_RGBA2GRAY)
        ocr_image_grey = cv2.cvtColor(grey_image_1_channel, cv2.COLOR_GRAY2BGR)



        original_results = self.run(ocr_image)
        grey_results = self.run(ocr_image_grey)

        merged = self.merge_best_bbox(original_results, grey_results)

        texts = [text for _, text, _ in merged]
        uniq_order = []
        seen = {}

        for t in texts:
            if t not in seen:
                seen[t] = len(uniq_order)
                uniq_order.append(t)
        # batch translate
        try:
            translated_uniq = self.translator.translate_many(uniq_order, target_lang="EN-US")
            translated_texts = [translated_uniq[seen[t]] for t in texts]
        except Exception as e:
            # still show the OCR boxes with the original text
            translated_texts = texts
            self.error.emit(f"Translation failed, showing original text.\n\n{e}")

        self.result_ready.emit(self.to_detections(merged, translated_texts))