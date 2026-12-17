"""Geometry-based layout reconstruction shared by native-PDF words and OCR words.

words -> rows (y clustering) -> cells (x-gap splitting) -> tables (column-aligned runs).
Keeping words with boxes means table headers, rows and totals stay related instead of being
flattened into one string."""
import re
import statistics
from dataclasses import dataclass, field


@dataclass
class W:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    conf: float | None = None  # OCR confidence 0-100; None for native text


@dataclass
class Cell:
    text: str
    bbox: list[float]
    conf: float | None = None
    low_conf: bool = False

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def x1(self) -> float:
        return self.bbox[2]


@dataclass
class Line:
    cells: list[Cell]
    bbox: list[float]

    @property
    def text(self) -> str:
        return " | ".join(c.text for c in self.cells) if len(self.cells) > 1 else (self.cells[0].text if self.cells else "")

    def to_json(self) -> dict:
        return {"text": self.text, "bbox": [round(v, 2) for v in self.bbox],
                "cells": [{"text": c.text, "bbox": [round(v, 2) for v in c.bbox],
                           "conf": None if c.conf is None else round(c.conf, 1), "low_conf": c.low_conf}
                          for c in self.cells]}


def _union(boxes: list[list[float]]) -> list[float]:
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _residual_slope(words: list[W], med_h: float) -> float:
    """Residual text-line tilt (dy/dx) left after OCR deskew, found by maximising the sharpness of the row
    histogram (projection profile). Returns 0 unless a tilt is clearly better than none, so clean pages
    (every native PDF) are untouched."""
    if len(words) < 30:
        return 0.0
    xs = [(w.x0 + w.x1) / 2 for w in words]
    ys = [(w.y0 + w.y1) / 2 for w in words]
    bin_w = max(med_h * 0.5, 1.0)

    def sharp(k: float) -> float:
        h: dict[int, int] = {}
        for x, y in zip(xs, ys):
            b = int((y - k * x) // bin_w)
            h[b] = h.get(b, 0) + 1
        return float(sum(v * v for v in h.values()))

    base = sharp(0.0)
    best_k, best = 0.0, base
    for i in range(-30, 31):  # +-0.03 rad ~ +-1.7 degrees, 0.001 steps
        k = i / 1000.0
        v = sharp(k)
        if v > best:
            best_k, best = k, v
    return best_k if best > base * 1.08 else 0.0


def build_lines(words: list[W], low_conf_threshold: float = 60.0) -> list[Line]:
    words = [w for w in words if w.text and w.text.strip()]
    if not words:
        return []
    med_h = statistics.median(max(w.y1 - w.y0, 1.0) for w in words)
    # --- rows (clustered on a tilt-compensated baseline so a residual scan skew cannot split one row in two)
    slope = _residual_slope(words, med_h)

    def key_y(w: W) -> float:
        return (w.y0 + w.y1) / 2 - slope * (w.x0 + w.x1) / 2

    ordered = sorted(words, key=lambda w: (key_y(w), w.x0))
    rows: list[list[W]] = []
    row_y: list[float] = []
    for w in ordered:
        yc = key_y(w)
        if rows and abs(yc - row_y[-1]) <= 0.55 * med_h:
            rows[-1].append(w)
            row_y[-1] = sum(key_y(x) for x in rows[-1]) / len(rows[-1])
        else:
            rows.append([w])
            row_y.append(yc)
    lines: list[Line] = []
    gap_limit = 0.9 * med_h
    for row in rows:
        row.sort(key=lambda w: w.x0)
        cells_words: list[list[W]] = [[]]
        for w in row:
            if w.text.strip() == "|":  # printed separator in the source -> hard cell break
                if cells_words[-1]:
                    cells_words.append([])
                continue
            if cells_words[-1] and (w.x0 - cells_words[-1][-1].x1) > gap_limit:
                cells_words.append([])
            cells_words[-1].append(w)
        cells: list[Cell] = []
        for cw in cells_words:
            if not cw:
                continue
            confs = [w.conf for w in cw if w.conf is not None]
            conf = sum(confs) / len(confs) if confs else None
            cells.append(Cell(text=" ".join(w.text for w in cw), bbox=_union([[w.x0, w.y0, w.x1, w.y1] for w in cw]),
                              conf=conf, low_conf=conf is not None and conf < low_conf_threshold))
        if cells:
            lines.append(Line(cells=cells, bbox=_union([c.bbox for c in cells])))
    return lines


# ---------------------------------------------------------------- tables
_NUM = re.compile(r"^[\(\-]?[₹$€£]?\s*\d[\d,]*(\.\d+)?\)?-?%?$")


def is_numeric(t: str) -> bool:
    return bool(_NUM.match(t.strip().replace("INR", "").replace("Rs.", "").strip()))


@dataclass
class Table:
    header: list[str]
    col_x: list[tuple[float, float]]
    rows: list[list[str | None]] = field(default_factory=list)
    row_boxes: list[list[float]] = field(default_factory=list)
    cell_boxes: list[list[list[float] | None]] = field(default_factory=list)
    row_low_conf: list[bool] = field(default_factory=list)
    bbox: list[float] | None = None
    continued: bool = False

    def to_json(self) -> dict:
        return {"header": self.header, "columns": [{"x0": round(a, 1), "x1": round(b, 1)} for a, b in self.col_x],
                "continued": self.continued, "bbox": self.bbox and [round(v, 2) for v in self.bbox],
                "rows": [{"cells": r, "bbox": [round(v, 2) for v in b], "needs_review": lc,
                          "cell_boxes": [None if cb is None else [round(v, 2) for v in cb] for cb in cbs]}
                         for r, b, cbs, lc in zip(self.rows, self.row_boxes, self.cell_boxes, self.row_low_conf)]}


def _col_index(cell: Cell, col_x: list[tuple[float, float]]) -> int:
    best, best_d = 0, 1e9
    for i, (hx0, hx1) in enumerate(col_x):
        d = min(abs(cell.x0 - hx0), abs(cell.x1 - hx1))  # left- or right-aligned columns
        if d < best_d:
            best, best_d = i, d
    return best


def _aligns(line: Line, col_x: list[tuple[float, float]], tol: float) -> bool:
    if len(line.cells) < max(3, int(0.6 * len(col_x))):
        return False
    ok = 0
    for c in line.cells:
        if any(abs(c.x0 - a) <= tol or abs(c.x1 - b) <= tol for a, b in col_x):
            ok += 1
    return ok >= 0.7 * len(line.cells)


def _header_like(line: Line) -> bool:
    if len(line.cells) < 3:
        return False
    nonnum = sum(1 for c in line.cells if not is_numeric(c.text))
    return nonnum >= 0.75 * len(line.cells)


_HEADER_VOCAB = re.compile(r"\b(description|item|qty|quantity|rate|price|amount|total|sku|hsn|unit)\b", re.I)


def _known_header(header: list[str]) -> bool:
    """A one-row table is only trusted when the header clearly looks like a line-item header."""
    return sum(1 for h in header if _HEADER_VOCAB.search(h)) >= 3


def detect_tables(lines: list[Line], carry_cols: list[tuple[float, float]] | None = None,
                  carry_header: list[str] | None = None) -> tuple[list[Table], list[int]]:
    """Return tables and the set of line indexes consumed by them (header + rows)."""
    tables: list[Table] = []
    consumed: list[int] = []
    tol = 9.0
    i = 0
    # continuation of a table from the previous page (header not repeated)
    if carry_cols and lines and _aligns(lines[0], carry_cols, tol) and not _header_like(lines[0]):
        t = Table(header=carry_header or [], col_x=carry_cols, continued=True)
        i = _consume_rows(lines, 0, t, tol, consumed)
        if t.rows:
            tables.append(t)
    while i < len(lines):
        ln = lines[i]
        if _header_like(ln):
            col_x = [(c.x0, c.x1) for c in ln.cells]
            t = Table(header=[c.text for c in ln.cells], col_x=col_x)
            j = _consume_rows(lines, i + 1, t, tol, consumed)
            if len(t.rows) >= 2 or (len(t.rows) == 1 and _known_header(t.header)):
                consumed.extend([i])
                t.bbox = _union([ln.bbox] + t.row_boxes)
                tables.append(t)
                i = j
                continue
            for k in range(len(t.rows)):  # not a real table: release rows
                consumed.pop()
        i += 1
    for t in tables:
        if t.bbox is None and t.row_boxes:
            t.bbox = _union(t.row_boxes)
    return tables, sorted(set(consumed))


def _consume_rows(lines: list[Line], start: int, t: Table, tol: float, consumed: list[int]) -> int:
    j = start
    while j < len(lines) and _aligns(lines[j], t.col_x, tol):
        ln = lines[j]
        row: list[str | None] = [None] * len(t.col_x)
        boxes: list[list[float] | None] = [None] * len(t.col_x)
        for c in ln.cells:
            k = _col_index(c, t.col_x)
            row[k] = c.text if row[k] is None else row[k] + " " + c.text
            boxes[k] = c.bbox if boxes[k] is None else _union([boxes[k], c.bbox])
        t.rows.append(row)
        t.row_boxes.append(ln.bbox)
        t.cell_boxes.append(boxes)
        t.row_low_conf.append(any(c.low_conf for c in ln.cells))
        consumed.append(j)
        j += 1
    return j
