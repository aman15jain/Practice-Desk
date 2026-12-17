"""OCR: OpenCV preprocessing + Tesseract.

Pipeline: grayscale -> orientation fix (Tesseract OSD, 90° steps) -> projection-profile deskew
-> CLAHE contrast -> Tesseract word boxes + confidences. Every word box is mapped back through the
inverse of the applied transform so it refers to the ORIGINAL page, which is what the viewer shows.
Invoked only for pages that have no usable native text (see pipeline.plan)."""
import logging
from dataclasses import dataclass

import cv2
import numpy as np
import pytesseract

from app.core.errors import PermanentError, TransientError
from app.services.extraction.layout import W

logger = logging.getLogger(__name__)


@dataclass
class OcrResult:
    words: list[W]            # boxes in ORIGINAL image pixel coordinates
    mean_conf: float | None
    rotation: int             # degrees applied (0/90/180/270)
    skew: float               # degrees applied by deskew
    width: int
    height: int


def _rotate_matrix(angle: float, w: int, h: int, expand: bool = False) -> tuple[np.ndarray, tuple[int, int]]:
    cx, cy = w / 2, h / 2
    m = cv2.getRotationMatrix2D((cx, cy), angle, 1.0)
    if expand:
        cos, sin = abs(m[0, 0]), abs(m[0, 1])
        nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
        m[0, 2] += nw / 2 - cx
        m[1, 2] += nh / 2 - cy
        return m, (nw, nh)
    return m, (w, h)


def _to3(m: np.ndarray) -> np.ndarray:
    return np.vstack([m, [0, 0, 1]])


def _skew_score(binary: np.ndarray, angle: float) -> float:
    h, w = binary.shape
    m, _ = _rotate_matrix(angle, w, h)
    rot = cv2.warpAffine(binary, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
    return float(np.var(rot.sum(axis=1)))


def estimate_skew(gray: np.ndarray) -> float:
    """Projection-profile skew search: the angle that makes text rows sharpest wins."""
    scale = 800 / max(gray.shape[1], 1)
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else gray
    _, binary = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    best = max(np.arange(-12, 12.1, 1.0), key=lambda a: _skew_score(binary, a))
    best = max(np.arange(best - 1, best + 1.01, 0.25), key=lambda a: _skew_score(binary, a))
    return float(best)


def detect_orientation(gray: np.ndarray) -> int:
    """Return clockwise degrees needed to make the page upright (0, 90, 180, 270)."""
    try:
        osd = pytesseract.image_to_osd(gray, output_type=pytesseract.Output.DICT, config="--psm 0")
        if float(osd.get("orientation_conf", 0)) >= 2.0:
            return int(osd.get("rotate", 0)) % 360
    except pytesseract.TesseractError:
        pass  # OSD fails on sparse/handwritten pages; fall through to "upright"
    except pytesseract.TesseractNotFoundError as e:
        raise TransientError("Tesseract is not installed") from e
    return 0


def preprocess(img: np.ndarray) -> tuple[np.ndarray, np.ndarray, int, float]:
    """Return (processed gray, 3x3 matrix original->processed, rotation, skew)."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img.copy()
    h, w = gray.shape
    M = np.eye(3)
    rotation = detect_orientation(gray)
    if rotation:
        # Tesseract's "rotate" is the clockwise rotation to apply; OpenCV angles are counter-clockwise.
        m, (nw, nh) = _rotate_matrix(-rotation, w, h, expand=True)
        gray = cv2.warpAffine(gray, m, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=255)
        M = _to3(m) @ M
        h, w = gray.shape
    skew = estimate_skew(gray)
    if abs(skew) >= 0.3:
        m, _ = _rotate_matrix(skew, w, h)
        gray = cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        M = _to3(m) @ M
    gray = cv2.fastNlMeansDenoising(gray, None, h=7, templateWindowSize=7, searchWindowSize=15)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    return gray, M, rotation, skew


def _map_box(box: tuple[float, float, float, float], inv: np.ndarray) -> list[float]:
    x0, y0, x1, y1 = box
    pts = np.array([[x0, y0, 1], [x1, y0, 1], [x1, y1, 1], [x0, y1, 1]], dtype=float).T
    o = inv @ pts
    return [float(o[0].min()), float(o[1].min()), float(o[0].max()), float(o[1].max())]


def run_ocr(img: np.ndarray, *, lang: str = "eng") -> OcrResult:
    h0, w0 = img.shape[:2]
    gray, M, rotation, skew = preprocess(img)
    inv = np.linalg.inv(M)
    try:
        data = pytesseract.image_to_data(gray, lang=lang, config="--psm 6", output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractNotFoundError as e:
        raise TransientError("Tesseract is not installed on this worker") from e
    except pytesseract.TesseractError as e:
        raise PermanentError(f"OCR failed: {str(e)[:200]}", code="ocr_failed") from e
    words: list[W] = []
    for i, txt in enumerate(data["text"]):
        txt = (txt or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if not txt or conf < 0:
            continue
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        b = _map_box((x, y, x + w, y + h), inv)
        words.append(W(b[0], b[1], b[2], b[3], txt, conf))
    mean_conf = (sum(w.conf for w in words) / len(words)) if words else None
    return OcrResult(words=words, mean_conf=mean_conf, rotation=rotation, skew=skew, width=w0, height=h0)
