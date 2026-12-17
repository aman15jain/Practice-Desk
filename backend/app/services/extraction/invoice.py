"""Deterministic invoice understanding on top of layout (cells/tables).

Principles: missing -> None (never 0); extracted numbers are never "corrected"; every value keeps
page + bbox + source text; mismatches are reported as warnings."""
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation

from app.services.extraction.layout import Cell, Line, Table, is_numeric

GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]$")
CURRENCIES = {"INR", "USD", "EUR", "GBP", "AED", "SGD", "AUD", "CAD", "JPY"}

SECTION_RES = [
    ("seller", re.compile(r"^(supplier|seller|vendor|billed from|from)\b[^:]*$", re.I)),
    ("bill_to", re.compile(r"^(bill(ed)? to|buyer|customer|sold to|invoice to)\b[^:]*$", re.I)),
    ("ship_to", re.compile(r"^(consignee|ship(ped)? to|deliver(y)? to)\b[^:]*$", re.I)),
    ("reference", re.compile(r"^(reference|dispatch|order)\b[^:]*$", re.I)),
]
DATE_FORMATS = ["%d %b %Y", "%d %B %Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%Y", "%d/%m/%y", "%d %b %y"]
DATE_RE = re.compile(r"\b(\d{1,2}\s+[A-Za-z]{3,9}\.?,?\s+\d{2,4}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2})\b")
AMOUNT_RE = re.compile(r"(?:INR|Rs\.?|₹|\$|USD|EUR)?\s*(\(?-?[\d,]+(?:\.\d+)?\)?-?)\s*(?:CR|DR)?$", re.I)


@dataclass
class FieldRec:
    name: str
    value: str | None
    page: int
    bbox: list[float] | None
    source_text: str | None
    method: str = "native"
    value_type: str = "string"
    confidence: float | None = None
    needs_review: bool = False


@dataclass
class ItemRec:
    row_index: int
    page: int
    sku: str | None
    description: str | None
    quantity: Decimal | None
    unit: str | None
    unit_price: Decimal | None
    amount: Decimal | None
    extra: dict
    bbox: list[float] | None
    source_text: str
    needs_review: bool = False


@dataclass
class WarnRec:
    code: str
    message: str
    page: int | None = None
    bbox: list[float] | None = None
    source_text: str | None = None
    severity: str = "warning"
    detail: dict = field(default_factory=dict)


@dataclass
class PageLayout:
    page: int
    method: str
    lines: list[Line]
    tables: list[Table]
    table_line_idx: set[int]


@dataclass
class InvoiceResult:
    fields: list[FieldRec]
    items: list[ItemRec]
    warnings: list[WarnRec]
    totals: dict


# ------------------------------------------------------------------ helpers
def parse_amount(text: str | None) -> Decimal | None:
    """Parse '1,240.00', '(500.00)', '-12', '500.00-', 'INR 5' -> Decimal. Returns None if not a number."""
    if text is None:
        return None
    t = text.strip()
    if not t:
        return None
    m = AMOUNT_RE.search(t)
    if not m or not any(ch.isdigit() for ch in t):
        return None
    raw = m.group(1)
    neg = raw.startswith("(") or raw.startswith("-") or raw.endswith("-") or t.upper().endswith("DR")
    digits = raw.strip("()-").replace(",", "")
    try:
        v = Decimal(digits)
    except InvalidOperation:
        return None
    return -v if neg else v


def parse_date(text: str) -> tuple[str, bool] | None:
    m = DATE_RE.search(text)
    if not m:
        return None
    raw = m.group(1)
    cleaned = raw.replace(",", "").replace(".", " ") if re.search(r"[A-Za-z]", raw) else raw
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned.title() if re.search("[A-Za-z]", cleaned) else cleaned, f).date().isoformat(), True
        except ValueError:
            continue
    return raw, False  # found something date-like we cannot normalise: keep raw and flag


def _col_key(c: Cell) -> int:
    return int(round(c.x0 / 25.0))


def _classify_doc(page1_lines: list[Line], all_text: str) -> str:
    head = " ".join(l.text for l in page1_lines[:8]).lower()
    if "credit note" in head or "credit memo" in head:
        return "credit_note"
    if "debit note" in head:
        return "debit_note"
    if re.search(r"\b(gst\s+)?registration\b", head) and not re.search(r"\binvoice\b", head):
        return "registration"
    if "register" in head or "register" in all_text[:400].lower():
        return "register"
    if "agreement" in head or "contract" in head:
        return "agreement"
    if "notice" in head or "incident" in head:
        return "notice"
    if re.search(r"\binvoice\b", head) or re.search(r"\btax invoice\b", head):
        return "invoice"
    low = all_text.lower()
    if re.search(r"\b(invoice|bill)\b", low) and re.search(r"\b(total|amount due|subtotal|grand total)\b", low):
        return "invoice"
    return "other"


# ------------------------------------------------------------------ header canonicalisation
def _canon_header(h: str) -> str | None:
    t = re.sub(r"[^a-z/ ]", " ", (h or "").lower()).strip()
    if re.search(r"\b(description|item|particular|product|goods|service|details)\b", t):
        return "description"
    if re.search(r"\b(sku|item code|part)\b", t) or t == "code":
        return "sku"
    if re.search(r"\bhsn|sac\b", t):
        return "hsn"
    if re.search(r"\b(qty|quantity|units)\b", t):
        return "quantity"
    if re.search(r"\b(rate|unit price|price|unit cost)\b", t):
        return "unit_price"
    if re.search(r"\bgst|tax rate|vat\b", t) and "taxable" not in t and "tax inr" not in t:
        return "tax_rate"
    if re.search(r"\b(amount|line total|taxable|value|total)\b", t):
        return "amount"
    return None


def _amount_col(canon: list[str | None], header: list[str]) -> int | None:
    pri = ["amount", "line total", "taxable", "total", "value"]
    best = None
    best_p = 99
    for i, c in enumerate(canon):
        if c != "amount":
            continue
        low = header[i].lower()
        p = next((k for k, w in enumerate(pri) if w in low), 98)
        if p < best_p:
            best, best_p = i, p
    return best


def _split_qty(text: str | None) -> tuple[Decimal | None, str | None]:
    if not text:
        return None, None
    m = re.match(r"^\s*([\d,]+(?:\.\d+)?)\s*([A-Za-z./]+)?\s*$", text)
    if not m:
        return None, None
    try:
        return Decimal(m.group(1).replace(",", "")), m.group(2)
    except InvalidOperation:
        return None, None


LABEL_TOTAL = re.compile(r"^((printed|grand|invoice|final|net)\s+)?total\b|^amount\s+(due|payable)|^total\s+(due|amount|payable)|^balance\s+due|^invoice\s+total|^net\s+payable", re.I)
LABEL_SUBTOTAL = re.compile(r"^sub\s*-?\s*total|^net\s+taxable|^taxable\s+(value|amount)|^total\s+before\s+tax|^net\s+amount", re.I)
LABEL_TAX = re.compile(r"^(igst|cgst|sgst|utgst|gst|vat|tax|cess)\b", re.I)
LABEL_CHARGE = re.compile(r"^(handling|freight|carriage|shipping|delivery charge|discount|round(ing)?[- ]?off|packing|insurance|surcharge|adjustment|other charges?)", re.I)


def _label_amount(line: Line) -> tuple[str, Decimal, Cell] | None:
    cells = line.cells
    if len(cells) == 1:
        t = cells[0].text
        m = re.match(r"^([A-Za-z][A-Za-z0-9 /&()%.@,\-]*?)\s*[:\-]?\s+(?:INR|Rs\.?|₹|\$)?\s*(\(?-?[\d,]+\.\d{2}\)?-?)$", t)
        if m:
            v = parse_amount(m.group(2))
            if v is not None:
                return m.group(1).strip(), v, cells[0]
        return None
    last = cells[-1]
    lab = " ".join(c.text for c in cells[:-1] if not re.fullmatch(r"(INR|Rs\.?|₹|\$)", c.text.strip(), re.I)).strip(" :")
    v = parse_amount(last.text) if is_numeric(re.sub(r"^(INR|Rs\.?|₹)\s*", "", last.text.strip(), flags=re.I)) else None
    if v is not None and lab and re.search(r"[A-Za-z]", lab) and len(lab) <= 60:
        return lab, v, last
    return None


# ------------------------------------------------------------------ main
def parse_document(pages: list[PageLayout]) -> tuple[str, InvoiceResult | None]:
    all_text = "\n".join(l.text for p in pages for l in p.lines)
    page1 = pages[0].lines if pages else []
    doc_type = _classify_doc(page1, all_text)
    if doc_type == "registration":
        return doc_type, _parse_registration(pages)
    if doc_type not in ("invoice", "credit_note", "debit_note"):
        return doc_type, None
    return doc_type, _parse_invoice(pages, doc_type)


def _parse_registration(pages: list[PageLayout]) -> InvoiceResult:
    """GST registration record: who the REGISTRANT is and the GSTIN printed for them.
    The GSTIN is validated against the 15-character format. A value that fails (typically an OCR
    misread such as 0/O or Z/2) is kept verbatim, flagged for review, and NEVER silently repaired."""
    fields: list[FieldRec] = []
    warns: list[WarnRec] = []
    seen: set[str] = set()
    for pg in pages:
        method = "ocr" if pg.method == "ocr" else "native"
        for line in pg.lines:
            for cell in line.cells:
                m = re.match(r"^([A-Za-z][A-Za-z /.&()\-]{1,40}?)\s*:\s*(.+)$", cell.text.strip())
                if not m:
                    continue
                label, val = m.group(1).strip().lower(), m.group(2).strip()
                if label in ("legal name",) and "registrant_name" not in seen:
                    seen.add("registrant_name")
                    _add(fields, "registrant_name", val, pg.page, cell, method)
                elif label == "trade name" and "trade_name" not in seen:
                    seen.add("trade_name")
                    _add(fields, "trade_name", val, pg.page, cell, method)
                elif "gstin" in label and "registrant_gstin" not in seen:
                    seen.add("registrant_gstin")
                    raw = val.split()[0] if val.split() else val
                    valid = bool(GSTIN_RE.match(raw.upper()))
                    note = "" if valid else (f"  [format check FAILED: {len(raw)} characters read; a GSTIN has 15 "
                                             "(2 digits, 5 letters, 4 digits, letter, alphanumeric, 'Z', alphanumeric). "
                                             "Likely OCR misread; verify against the original image.]")
                    _add(fields, "registrant_gstin", raw, pg.page, cell, method, cell.text + note, "gstin", review=not valid)
                    if not valid:
                        warns.append(WarnRec("GSTIN_FORMAT_INVALID",
                                             f"The GSTIN read from this document ('{raw}') is not a valid 15-character GSTIN, "
                                             "most likely an OCR misread. It is shown as read and flagged; it was not corrected.",
                                             pg.page, cell.bbox, cell.text, "warning", {"read_value": raw, "length": len(raw)}))
                elif label in ("main activity", "business activity") and "main_activity" not in seen:
                    seen.add("main_activity")
                    _add(fields, "main_activity", val, pg.page, cell, method)
                elif label.startswith("constitution") and "constitution" not in seen:
                    seen.add("constitution")
                    _add(fields, "constitution", val, pg.page, cell, method)
    if "registrant_gstin" not in seen:
        warns.append(WarnRec("FIELD_NOT_FOUND", "No GSTIN was found on this registration record.", 1, None, None, "warning", {}))
    return InvoiceResult(fields=fields, items=[], warnings=warns, totals={})


def _add(fields: list[FieldRec], name: str, value: str | None, page: int, cell: Cell | None, method: str,
         source: str | None = None, vtype: str = "string", review: bool = False) -> None:
    low = bool(cell and cell.low_conf)
    fields.append(FieldRec(name=name, value=value, page=page, bbox=cell.bbox if cell else None,
                           source_text=source if source is not None else (cell.text if cell else None),
                           method=method, value_type=vtype, confidence=(cell.conf if cell else None),
                           needs_review=review or low))


def _parse_invoice(pages: list[PageLayout], doc_type: str) -> InvoiceResult:
    fields: list[FieldRec] = []
    warns: list[WarnRec] = []
    found: dict[str, FieldRec] = {}

    def put(name, value, page, cell, vtype="string", review=False, source=None, method=None):
        if name in found and found[name].value is not None:
            return
        m = method or ("ocr" if pages[page - 1].method == "ocr" else "native")
        _add(fields, name, value, page, cell, m, source, vtype, review)
        found[name] = fields[-1]

    for pg in pages:
        section: dict[int, str] = {}
        expecting_name: dict[int, str] = {}
        in_table_rows = pg.table_line_idx
        for li, line in enumerate(pg.lines):
            if li in in_table_rows:
                continue
            for ci, cell in enumerate(line.cells):
                t = cell.text.strip()
                key = _col_key(cell)
                # ---- section headings ("SUPPLIER / BILLED FROM", "BILL TO", ...)
                sec = next((name for name, rx in SECTION_RES if rx.match(t) and len(t.split()) <= 6 and ":" not in t), None)
                if sec and (t.isupper() or len(line.cells) <= 2):
                    section[key] = sec
                    expecting_name[key] = sec
                    continue
                # ---- first free-text line under a heading is the party name (text-invoice layout)
                if key in expecting_name and ":" not in t and not is_numeric(t) and len(t) > 2:
                    sname = expecting_name.pop(key)
                    if sname == "seller":
                        put("vendor", t, pg.page, cell)
                        put("seller_name", t, pg.page, cell)
                    elif sname == "bill_to":
                        put("bill_to_name", t, pg.page, cell)
                    elif sname == "ship_to":
                        put("ship_to_name", t, pg.page, cell)
                    continue
                m = re.match(r"^([A-Za-z][A-Za-z /.&()\-]{1,40}?)\s*:\s*(.+)$", t)
                if m:
                    label, val = m.group(1).strip().lower(), m.group(2).strip()
                    sec_now = section.get(key)
                    expecting_name.pop(key, None)
                    if re.match(r"^(legal name|name|company|vendor|supplier|seller)$", label):
                        if sec_now == "seller" or label in ("legal name", "vendor", "supplier", "seller"):
                            put("vendor", val, pg.page, cell)
                            put("seller_name", val, pg.page, cell)
                        elif sec_now == "bill_to":
                            put("bill_to_name", val, pg.page, cell)
                        elif sec_now == "ship_to":
                            put("ship_to_name", val, pg.page, cell)
                    elif "gstin" in label or label in ("gst no", "gst number", "gst"):
                        role = {"seller": "seller_gstin", "bill_to": "bill_to_gstin", "ship_to": "ship_to_gstin"}.get(sec_now or "", "gstin")
                        valid = bool(GSTIN_RE.match(val.upper()))
                        put(role, val, pg.page, cell, vtype="gstin", review=not valid,
                            source=t + ("" if valid else "  [not a valid 15-character GSTIN format]"))
                        if role == "seller_gstin":
                            put("gstin", val, pg.page, cell, vtype="gstin", review=not valid)
                    elif label.startswith("manufacturer"):
                        put("manufacturer_name", val, pg.page, cell)
                    elif re.match(r"^(tax\s+)?(invoice|inv|document|doc|bill|credit\s*note|debit\s*note)\s*(no|number|num|#)\.?$", label):
                        put("invoice_number", val.split()[0], pg.page, cell)
                    elif re.match(r"^(po\s*/\s*)?original\s+invoice$|^against\s+invoice$|^original\s+invoice\s+(no|ref)", label):
                        put("original_invoice_or_po_ref", val.split()[0], pg.page, cell)
                    elif re.match(r"^(invoice\s+|bill\s+|issue\s+)?date$", label):
                        d = parse_date(val)
                        if d:
                            put("invoice_date", d[0], pg.page, cell, vtype="date", review=not d[1], source=t)
                    elif label == "currency":
                        cc = val.split()[0].upper()
                        put("currency", cc, pg.page, cell, review=cc not in CURRENCIES)
                    elif label in ("terms", "payment terms"):
                        put("payment_terms", val, pg.page, cell)
                    continue
                # ---- document header line: "<vendor?> | 02 Dec 2026 | Currency: INR" etc.
                if li < 6 and pg.page == 1:
                    d = parse_date(t) if DATE_RE.search(t) and len(t) <= 24 else None
                    if d:
                        put("invoice_date", d[0], pg.page, cell, vtype="date", review=not d[1], source=t)
                    if t.upper() in CURRENCIES and len(line.cells) > 1:
                        put("currency", t.upper(), pg.page, cell)
                    mt = re.match(r"^(?:tax\s+)?(?:invoice|credit\s*note|debit\s*note)\s+#?([A-Z0-9][A-Z0-9/_\-]{2,})$", t, re.I)
                    if mt and len(line.cells) == 1:
                        put("invoice_number", mt.group(1), pg.page, cell)

    # --- header line fallbacks (document number / vendor from header line cells)
    p1 = pages[0]
    for li, line in enumerate(p1.lines[:6]):
        texts = [c.text.strip() for c in line.cells]
        if len(texts) >= 2 and any(DATE_RE.search(x) for x in texts[1:]) and "vendor" not in found:
            first = line.cells[0]
            if not re.search(r"\d{4}", first.text) and ":" not in first.text and not re.fullmatch(r"[A-Z]{1,5}-?\d+", first.text.strip()):
                put("vendor", first.text.strip(), 1, first)
                put("seller_name", first.text.strip(), 1, first)
        if len(texts) >= 2 and "invoice_number" not in found and any(DATE_RE.search(x) for x in texts[1:]):
            if re.fullmatch(r"[A-Z0-9][A-Z0-9/_\-]{2,}", texts[0]) and any(ch.isdigit() for ch in texts[0]):
                put("invoice_number", texts[0], 1, line.cells[0])
        for c in line.cells:
            if "currency" not in found:
                m = re.match(r"^currency\s*:\s*([A-Z]{3})$", c.text.strip(), re.I)
                if m:
                    put("currency", m.group(1).upper(), 1, c)
                elif c.text.strip().upper() in CURRENCIES and len(line.cells) > 1:
                    put("currency", c.text.strip().upper(), 1, c)

    # --- line items from the best table
    items: list[ItemRec] = []
    summary_start: dict[int, int] = {}
    row_idx = 0
    item_table_seen = False
    carry_canon: list[str | None] | None = None
    carry_header: list[str] = []
    for pg in pages:
        last_row_line = -1
        for t in pg.tables:
            header = t.header or carry_header
            canon = [_canon_header(h) for h in header] if t.header else (carry_canon or [])
            if not t.header and carry_canon is not None:
                canon = carry_canon
            if "description" not in canon or _amount_col(canon, header) is None:
                continue
            carry_canon, carry_header = canon, header
            item_table_seen = True
            amt_i = _amount_col(canon, header)
            for r, box, cboxes, lowc in zip(t.rows, t.row_boxes, t.cell_boxes, t.row_low_conf):
                get = lambda name: next((r[i] for i, c in enumerate(canon) if c == name and i < len(r)), None)
                desc = get("description")
                if desc and LABEL_TOTAL.match(desc.strip()) or (desc and LABEL_SUBTOTAL.match(desc.strip())):
                    continue
                amount_txt = r[amt_i] if amt_i < len(r) else None
                qty, unit = _split_qty(get("quantity"))
                price_txt = get("unit_price")
                amount = parse_amount(amount_txt) if amount_txt and is_numeric(amount_txt) else None
                price = parse_amount(price_txt) if price_txt and is_numeric(price_txt) else None
                if amount is None and desc is None:
                    continue
                row_idx += 1
                extra = {k: get(k) for k in ("hsn", "tax_rate") if get(k) is not None}
                item = ItemRec(row_index=row_idx, page=pg.page, sku=get("sku"), description=desc, quantity=qty, unit=unit,
                               unit_price=price, amount=amount, extra=extra, bbox=box,
                               source_text=" | ".join(x for x in r if x), needs_review=lowc)
                items.append(item)
                if qty is not None and price is not None and amount is not None:
                    if abs(qty * price - amount) > Decimal("0.05") and "tax_rate" not in extra:
                        pass
                    if abs(qty * price - amount) > Decimal("0.05"):
                        warns.append(WarnRec("ROW_ARITHMETIC_MISMATCH",
                                             f"Row {row_idx}: quantity × unit price = {qty * price} but the printed amount is {amount}.",
                                             pg.page, box, item.source_text, "warning",
                                             {"row_index": row_idx, "quantity": str(qty), "unit_price": str(price),
                                              "printed_amount": str(amount), "computed": str(qty * price)}))
                if amount is None:
                    warns.append(WarnRec("MISSING_AMOUNT", f"Row {row_idx} has no readable amount; left as null.",
                                         pg.page, box, item.source_text, "warning", {"row_index": row_idx}))
                if lowc:
                    warns.append(WarnRec("LOW_CONFIDENCE_ROW", f"Row {row_idx} contains low-confidence OCR text; review against the source.",
                                         pg.page, box, item.source_text, "warning", {"row_index": row_idx}))
            last_row_line = max(last_row_line, max(pg.table_line_idx) if pg.table_line_idx else -1)
        summary_start[pg.page] = last_row_line

    # --- summary lines (subtotal / tax / charges / total) outside table rows
    subtotal = None
    taxes: list[tuple[str, Decimal, FieldRec]] = []
    charges: list[tuple[str, Decimal, FieldRec]] = []
    total = None
    for pg in pages:
        for li, line in enumerate(pg.lines):
            if li in pg.table_line_idx:
                continue
            la = _label_amount(line)
            if not la:
                continue
            label, val, cell = la
            lab = label.strip()
            srcpage = pg.page
            method = "ocr" if pg.method == "ocr" else "native"
            if LABEL_SUBTOTAL.match(lab):
                if subtotal is None:
                    _add(fields, "subtotal", str(val), srcpage, cell, method, line.text, "money")
                    subtotal = (val, fields[-1])
            elif LABEL_TOTAL.match(lab):
                rec = FieldRec("total", str(val), srcpage, cell.bbox, line.text, method, "money", cell.conf, cell.low_conf)
                fields.append(rec)
                total = (val, rec) if total is None or "due" in lab.lower() or "grand" in lab.lower() else total
            elif LABEL_TAX.match(lab):
                _add(fields, "tax", str(val), srcpage, cell, method, line.text, "money")
                taxes.append((lab, val, fields[-1]))
            elif LABEL_CHARGE.match(lab):
                _add(fields, "other_charge", str(val), srcpage, cell, method, line.text, "money")
                charges.append((lab, val, fields[-1]))
    # keep only the chosen total field in the field list (others noted as warnings)
    if total is not None:
        fields[:] = [f for f in fields if f.name != "total" or f is total[1]]

    # --- currency inference from table headers when never stated
    if "currency" not in found:
        for pg in pages:
            for t in pg.tables:
                for h in t.header:
                    m = re.search(r"\b(INR|USD|EUR|GBP)\b", h)
                    if m:
                        fields.append(FieldRec("currency", m.group(1), pg.page, None, h, "derived", "string", None, False))
                        found["currency"] = fields[-1]
                        break
                if "currency" in found:
                    break

    for name in ("vendor", "invoice_number", "invoice_date", "currency"):
        if name not in found:
            fields.append(FieldRec(name, None, 1, None, None, "derived", "date" if name == "invoice_date" else "string"))
            warns.append(WarnRec("FIELD_NOT_FOUND", f"'{name}' was not found on the document; stored as null (not zero).", 1,
                                 None, None, "info", {"field": name}))

    # --- reconciliation (report; never alter source values)
    amounts = [i.amount for i in items if i.amount is not None]
    rows_sum = sum(amounts, Decimal(0)) if amounts else None
    tax_sum = sum((v for _, v, _ in taxes), Decimal(0)) if taxes else None
    chg_sum = sum((v for _, v, _ in charges), Decimal(0)) if charges else None
    tol = Decimal("0.05")
    totals = {
        "rows_sum": None if rows_sum is None else str(rows_sum),
        "printed_subtotal": None if subtotal is None else str(subtotal[0]),
        "tax_total": None if tax_sum is None else str(tax_sum),
        "other_charges_total": None if chg_sum is None else str(chg_sum),
        "printed_total": None if total is None else str(total[0]),
        "computed_total": None, "rows_vs_subtotal_diff": None, "total_diff": None, "reconciled": None,
    }
    ok = True
    checked = False
    if rows_sum is not None and subtotal is not None:
        checked = True
        diff = rows_sum - subtotal[0]
        totals["rows_vs_subtotal_diff"] = str(diff)
        if abs(diff) > tol:
            ok = False
            f = subtotal[1]
            warns.append(WarnRec("TOTAL_MISMATCH",
                                 f"Sum of extracted line amounts is {rows_sum} but the printed subtotal is {subtotal[0]} (difference {diff}). Source values were not changed.",
                                 f.page, f.bbox, f.source_text, "error",
                                 {"kind": "rows_vs_subtotal", "rows_sum": str(rows_sum), "printed": str(subtotal[0]), "difference": str(diff)}))
    base = subtotal[0] if subtotal is not None else rows_sum
    if total is not None and base is not None:
        checked = True
        computed = base + (tax_sum or Decimal(0)) + (chg_sum or Decimal(0))
        totals["computed_total"] = str(computed)
        diff = computed - total[0]
        totals["total_diff"] = str(diff)
        if abs(diff) > tol:
            ok = False
            f = total[1]
            basis = "printed subtotal" if subtotal is not None else "sum of line amounts"
            warns.append(WarnRec("TOTAL_MISMATCH",
                                 f"{basis} {base} + tax {tax_sum or 0} + other charges {chg_sum or 0} = {computed}, but the printed total is {total[0]} (difference {diff}). Source values were not changed.",
                                 f.page, f.bbox, f.source_text, "error",
                                 {"kind": "components_vs_total", "computed": str(computed), "printed": str(total[0]), "difference": str(diff)}))
    elif total is not None and base is None:
        warns.append(WarnRec("NO_ROWS_TO_VERIFY", "A total is printed but no line-item amounts were extracted to verify it.",
                             total[1].page, total[1].bbox, total[1].source_text, "warning", {}))
    if total is None:
        warns.append(WarnRec("TOTAL_NOT_FOUND", "No printed total was found; total stored as null.", None, None, None, "warning", {}))
        fields.append(FieldRec("total", None, 1, None, None, "derived", "money"))
    if not item_table_seen:
        warns.append(WarnRec("NO_LINE_ITEMS", "No line-item table was detected on this document.", None, None, None, "warning", {}))
    totals["reconciled"] = ok if checked else None
    return InvoiceResult(fields=fields, items=items, warnings=warns, totals=totals)
