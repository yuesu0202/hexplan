"""Read augment titles from pixels with RapidOCR (ONNX models shipped in the rapidocr package; runs on the CPU).

Two modes:
- read_line: recognition only, on one title box whose position we already know. About 10 ms per card.
- detect: text detection + recognition on a larger region. About 1 s, so the runner uses it only now and then, to
  find the titles when the known boxes read nothing (first run, a different resolution or client) and re-measure
  the layout.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

REC_HEIGHT = 48     # the recognition model's input height


@dataclass
class TextBox:
    box: tuple[int, int, int, int]
    text: str
    score: float


def _prep(img: np.ndarray) -> np.ndarray:
    import cv2

    h, w = img.shape[:2]
    if h == 0 or w == 0:
        return img
    scale = REC_HEIGHT / h
    interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    return cv2.resize(img, (max(1, round(w * scale)), REC_HEIGHT), interpolation=interp)


class Reader:
    def __init__(self):
        from rapidocr import RapidOCR

        try:
            self._engine = RapidOCR(params={"Global.log_level": "error"})
        except Exception:       # older rapidocr without that parameter
            self._engine = RapidOCR()

    def read_line(self, img: np.ndarray) -> tuple[str, float]:
        """img: BGR pixels of one title box."""
        if img.size == 0:
            return "", 0.0
        out = self._engine(_prep(img), use_det=False, use_cls=False, use_rec=True)
        if not out.txts:
            return "", 0.0
        return str(out.txts[0]), float(out.scores[0])

    def detect(self, img: np.ndarray) -> list[TextBox]:
        out = self._engine(img, use_det=True, use_cls=False, use_rec=True)
        if out.boxes is None or not out.txts:
            return []
        res = []
        for pts, text, score in zip(out.boxes, out.txts, out.scores):
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            res.append(TextBox((int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))), str(text), float(score)))
        return res
