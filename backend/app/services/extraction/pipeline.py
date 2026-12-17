"""Extraction pipeline.

Per-page routing (documented in LLD/extraction-and-provenance.md):
  * native  : page has a text layer      -> PyMuPDF words+boxes (no OCR cost)
  * ocr     : no/insufficient text layer -> render 300 DPI, OpenCV preprocess, Tesseract
  * a PDF can mix both (e.g. digital cover + photographed page)
All routes produce words with boxes -> shared layout engine -> lines/cells/tables -> invoice parser."""
import io
import logging
import re
from dataclasses import dataclass, field

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageOps

from app.core.config import get_settings
from app.core.errors import PermanentError
from app.services.extraction.invoice import (FieldRec, InvoiceResult, ItemRec, PageLayout, WarnRec, parse_document)
from app.services.extraction.layout import W, build_lines, detect_tables

logger = logging.getLogger(__name__)
Image.MAX_IMAGE_PIXELS = 60_000_000


@dataclass
class PagePlan:
    page: int
    route: str  # native | ocr


@dataclass
class Plan:
    kind: str  # pdf | image
    page_count: int
    routes: list[PagePlan]

    @property
    def needs_ocr(self) -> bool:
        return any(r.route == "ocr" for r in self.routes)


@dataclass
class PageRec:
    page: int
    method: str
    text: str
    width: float
    height: float
    ocr_confidence: float | None
    needs_review: bool
    lines: list[dict]
    tables: list[dict]


@dataclass
class ExtractionOutput:
    page_count: int
    doc_type: str
    pages: list[PageRec]
    fields: list[FieldRec] = field(default_factory=list)
    items: list[ItemRec] = field(default_factory=list)
    warnings: list[WarnRec] = field(default_factory=list)
    totals: dict = field(default_factory=dict)


# ----------------------------------------------------------------- planning
def _open_pdf(data: bytes) -> pymupdf.Document:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:  # noqa: BLE001 - PyMuPDF raises several types for malformed input
        raise PermanentError("The PDF is damaged or not a valid PDF file and cannot be read.", code="corrupt_pdf") from e
    if doc.needs_pass or doc.is_encrypted:
        raise PermanentError("The PDF is password-protected.", code="encrypted_pdf")
    if doc.page_count == 0:
        raise PermanentError("The PDF contains no pages.", code="empty_pdf")
    return doc


def analyze(data: bytes, content_type: str) -> Plan:
    s = get_settings()
    if content_type == "application/pdf":
        doc = _open_pdf(data)
        if doc.page_count > s.max_pages_per_document:
            raise PermanentError(f"The PDF has {doc.page_count} pages; the limit is {s.max_pages_per_document}.",
                                 code="too_many_pages")
        routes = []
        for p in doc:
            chars = len(p.get_text("text").strip())
            routes.append(PagePlan(p.number + 1, "native" if chars >= s.native_min_chars_for_text_page else "ocr"))
        return Plan("pdf", doc.page_count, routes)
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
    except Exception as e:  # noqa: BLE001
        raise PermanentError("The image is damaged or unreadable.", code="unreadable_image") from e
    return Plan("image", 1, [PagePlan(1, "ocr")])


# ----------------------------------------------------------------- page extraction
def _native_words(page: pymupdf.Page) -> list[W]:
    return [W(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]


def _pdf_page_to_bgr(page: pymupdf.Page, dpi: int) -> np.ndarray:
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def _load_image(data: bytes) -> tuple[np.ndarray, float]:
    """Decode honouring EXIF orientation. Returns (BGR array, scale applied to the longest side)."""
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception as e:  # noqa: BLE001
        raise PermanentError("The image is damaged or unreadable.", code="unreadable_image") from e
    scale = 1.0
    longest = max(img.size)
    if longest > 4500:
        scale = 4000 / longest
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR), scale


def extract(data: bytes, content_type: str, plan: Plan) -> ExtractionOutput:
    from app.services.ocr.engine import run_ocr

    s = get_settings()
    pages: list[PageRec] = []
    layouts: list[PageLayout] = []
    warnings: list[WarnRec] = []
    carry_cols = None
    carry_header: list[str] | None = None

    pdf = _open_pdf(data) if plan.kind == "pdf" else None
    img_bgr, img_scale = (None, 1.0)
    if plan.kind == "image":
        img_bgr, img_scale = _load_image(data)

    for pp in plan.routes:
        conf = None
        if plan.kind == "pdf":
            page = pdf[pp.page - 1]
            width, height = float(page.rect.width), float(page.rect.height)
        else:
            height, width = img_bgr.shape[0] / img_scale, img_bgr.shape[1] / img_scale
        if pp.route == "native":
            words = _native_words(page)
            method = "native"
        else:
            method = "ocr"
            if plan.kind == "pdf":
                arr = _pdf_page_to_bgr(page, s.ocr_dpi)
                res = run_ocr(arr)
                k = 72.0 / s.ocr_dpi
            else:
                res = run_ocr(img_bgr)
                k = 1.0 / img_scale
            words = [W(w.x0 * k, w.y0 * k, w.x1 * k, w.y1 * k, w.text, w.conf) for w in res.words]
            conf = res.mean_conf
            if res.rotation:
                warnings.append(WarnRec("ORIENTATION_CORRECTED", f"Page was rotated {res.rotation}° to read it.",
                                        pp.page, None, None, "info", {"rotation": res.rotation}))
            if abs(res.skew) >= 0.3:
                warnings.append(WarnRec("SKEW_CORRECTED", f"Page skew of about {res.skew:.1f}° was corrected before OCR.",
                                        pp.page, None, None, "info", {"skew": round(res.skew, 2)}))
        lines = build_lines(words, s.ocr_min_word_confidence)
        tables, consumed = detect_tables(lines, carry_cols, carry_header)
        if tables:
            carry_cols, carry_header = tables[-1].col_x, tables[-1].header
        elif lines:
            carry_cols, carry_header = None, None
        needs_review = False
        if method == "ocr":
            if not words:
                needs_review = True
                warnings.append(WarnRec("NO_TEXT_FOUND", "No legible text was recognised on this page; it may be blank or illegible. Review the original.",
                                        pp.page, None, None, "warning", {}))
            else:
                if conf is not None and conf < s.ocr_page_review_confidence:
                    needs_review = True
                    warnings.append(WarnRec("PAGE_NEEDS_REVIEW", f"Average OCR confidence is {conf:.0f}%, below {s.ocr_page_review_confidence:.0f}%. Text on this page may be wrong; review against the original.",
                                            pp.page, None, None, "warning", {"mean_confidence": round(conf, 1)}))
                low_cells = [(c, ln) for ln in lines for c in ln.cells if c.low_conf]
                for c, ln in low_cells[:30]:
                    warnings.append(WarnRec("LOW_CONFIDENCE_OCR",
                                            f"Low-confidence text ({c.conf:.0f}%): possible handwriting or poor scan; not auto-accepted.",
                                            pp.page, c.bbox, c.text, "warning", {"confidence": round(c.conf or 0, 1), "text": c.text}))
                if len(low_cells) > 30:
                    warnings.append(WarnRec("LOW_CONFIDENCE_OCR", f"{len(low_cells) - 30} further low-confidence regions on this page were not listed individually.",
                                            pp.page, None, None, "info", {"omitted": len(low_cells) - 30}))
        text = "\n".join(l.text for l in lines)
        pages.append(PageRec(page=pp.page, method=method, text=text, width=width, height=height, ocr_confidence=conf,
                             needs_review=needs_review, lines=[l.to_json() for l in lines],
                             tables=[t.to_json() for t in tables]))
        layouts.append(PageLayout(pp.page, method, lines, tables, set(consumed)))

    doc_type, inv = parse_document(layouts)
    out = ExtractionOutput(page_count=plan.page_count, doc_type=doc_type, pages=pages, warnings=warnings)
    if inv:
        out.fields, out.items, out.totals = inv.fields, inv.items, inv.totals
        out.warnings += inv.warnings
    out.warnings += _register_checks(layouts, doc_type)
    return out


def _register_checks(layouts: list[PageLayout], doc_type: str) -> list[WarnRec]:
    """Completeness check for exports that print 'Records x to y of N'."""
    if doc_type != "register":
        return []
    total = None
    for pg in layouts:
        for ln in pg.lines:
            m = re.search(r"records\s+\d+\s+to\s+\d+\s+of\s+(\d+)", ln.text, re.I)
            if m:
                total = int(m.group(1))
    if total is None:
        return []
    rows = sum(1 for pg in layouts for t in pg.tables for r in t.rows if r and r[0] and r[0].strip().isdigit())
    if rows != total:
        return [WarnRec("ROW_COUNT_MISMATCH", f"The document states {total} records but {rows} table rows were extracted.",
                        None, None, None, "warning", {"stated": total, "extracted": rows})]
    return []
