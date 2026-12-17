"""Clause-aware chunking.

* Numbered sections ("13. Schedule C ...") and clauses ("13.2 Operative requirement") become
  separate chunks. Every clause chunk carries its section path and a link to a PARENT section chunk
  (full section text, not itself retrieved) used to give surrounding context.
* Repeated page headers/footers are stripped so boilerplate cannot outrank real clauses.
* Tables are chunked by row groups with the header repeated, rows rendered as "column: value".
* Invoices get a 'summary' chunk that states party roles explicitly (seller / bill-to / manufacturer
  / GST registrant) with provenance back to the source fields.
* Anything else is grouped into paragraph-sized text chunks."""
import re
from collections import Counter
from dataclasses import dataclass, field

class _Heading:
    """Headings are short title-like lines. A wrapped sentence that merely STARTS with a number
    ("01. An incident notice is not itself ...") must not be mistaken for one."""

    def __init__(self, rx: re.Pattern, max_len: int):
        self.rx, self.max_len = rx, max_len

    def match(self, text: str):
        t = text.strip()
        if len(t) > self.max_len or t.endswith((".", ",", ";")) or re.search(r"[.;]\s+\S", t.split(" ", 1)[-1]):
            return None
        return self.rx.match(t)


SECTION_RE = _Heading(re.compile(r"^(\d{1,2})\.\s+([A-Z0-9]\S*(?:\s+\S+){0,12})$"), 90)
CLAUSE_RE = _Heading(re.compile(r"^(\d{1,2}\.\d{1,2})\s+([A-Z0-9]\S*(?:\s+\S+){0,10})$"), 80)
MAX_CLAUSE_CHARS = 1400
MAX_TEXT_CHARS = 900
TABLE_GROUP = 8


@dataclass
class ChunkSpec:
    kind: str
    page_no: int
    end_page_no: int
    text: str
    section_path: str | None = None
    bbox: list[float] | None = None
    parent_key: str | None = None  # key of the parent section spec
    key: str | None = None
    needs_review: bool = False
    embed: bool = True


@dataclass
class _Line:
    page: int
    text: str
    bbox: list[float]
    low_conf: bool


def _norm(t: str) -> str:
    return re.sub(r"\d+", "#", t.strip().lower())


def _union(boxes: list[list[float]]) -> list[float] | None:
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _table_line_keys(page) -> set[tuple]:
    keys = set()
    for t in page.tables or []:
        for r in t["rows"]:
            keys.add(tuple(round(v, 1) for v in r["bbox"]))
        keys.add(("hdr", " | ".join(t["header"])))
    return keys


def _in_margin(line: dict, page) -> bool:
    """Running headers/footers live in the top/bottom bands; a clause heading that merely repeats
    on every page ("x.2 Operative requirement") sits mid-page and must never be stripped."""
    h = page.height or 842.0
    return line["bbox"][3] < 0.13 * h or line["bbox"][1] > 0.90 * h


def _page_lines(pages) -> tuple[list[_Line], set[str]]:
    n = len(pages)
    counts: Counter = Counter()
    for p in pages:
        for t in {_norm(l["text"]) for l in p.lines if _in_margin(l, p)}:
            counts[t] += 1
    boiler = {t for t, c in counts.items() if n >= 3 and c >= max(3, 0.6 * n)}
    out: list[_Line] = []
    for p in pages:
        tkeys = _table_line_keys(p)
        for l in p.lines:
            if _in_margin(l, p) and _norm(l["text"]) in boiler:
                continue
            if tuple(round(v, 1) for v in l["bbox"]) in tkeys or ("hdr", l["text"]) in tkeys:
                continue
            out.append(_Line(p.page_no, l["text"], l["bbox"], any(c.get("low_conf") for c in l["cells"])))
    return out, boiler


def _doc_title(pages, boiler: set[str]) -> str:
    if pages and pages[0].lines:
        for l in pages[0].lines[:3]:
            if _norm(l["text"]) in boiler:
                return l["text"].strip()
    return ""


def _split_long(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.;])\s+", text):
        if cur and len(cur) + len(sent) > limit:
            parts.append(cur.strip())
            cur = ""
        cur += sent + " "
    if cur.strip():
        parts.append(cur.strip())
    return parts


def chunk_document(doc_name: str, doc_type: str | None, pages, fields: list) -> list[ChunkSpec]:
    specs: list[ChunkSpec] = []
    lines, boiler = _page_lines(pages)
    title = _doc_title(pages, boiler) or doc_name

    # ---- prose: sections/clauses
    has_sections = any(CLAUSE_RE.match(l.text) for l in lines) and any(SECTION_RE.match(l.text) for l in lines)
    if has_sections:
        sec_key, sec_title, sec_lines = None, None, []
        clauses: list[tuple[str, list[_Line]]] = []

        def flush_section():
            nonlocal sec_key, sec_title, sec_lines, clauses
            if sec_key is None and not clauses:
                return
            full = (sec_title + "\n" if sec_title else "") + "\n".join(
                (h + "\n" if h else "") + "\n".join(x.text for x in ls) for h, ls in clauses)
            allls = [x for _, ls in clauses for x in ls]
            if sec_lines:
                allls = sec_lines + allls
            pn = allls[0].page if allls else 1
            specs.append(ChunkSpec("section", pn, allls[-1].page if allls else pn, full.strip(), sec_title,
                                   _union([x.bbox for x in allls if x.page == pn]), key=sec_key, embed=False))
            for head, ls in clauses:
                body = " ".join(x.text for x in ls)  # reflow wrapped prose lines into one paragraph
                path = f"{title} > {sec_title} > {head}" if sec_title and head else f"{title} > {sec_title or head}"
                for piece in _split_long(body, MAX_CLAUSE_CHARS):
                    first = ls[0]
                    specs.append(ChunkSpec("clause", first.page, ls[-1].page, f"{path}\n{head}\n{piece}".strip() if head else f"{path}\n{piece}",
                                           path, _union([x.bbox for x in ls if x.page == first.page]), parent_key=sec_key,
                                           needs_review=any(x.low_conf for x in ls)))
            sec_key, sec_title, sec_lines, clauses = None, None, [], []

        cur_head, cur_lines = None, []
        for l in lines:
            ms, mc = SECTION_RE.match(l.text), CLAUSE_RE.match(l.text)
            if mc and not (ms and not mc):
                if cur_lines or cur_head:
                    clauses.append((cur_head or "", cur_lines))
                cur_head, cur_lines = l.text, []
            elif ms:
                if cur_lines or cur_head:
                    clauses.append((cur_head or "", cur_lines))
                flush_section()
                sec_key, sec_title = f"sec-{ms.group(1)}-{l.page}", l.text
                cur_head, cur_lines = None, []
            else:
                cur_lines.append(l)
        if cur_lines or cur_head:
            clauses.append((cur_head or "", cur_lines))
        flush_section()
    else:
        group: list[_Line] = []
        size = 0

        def flush_group():
            nonlocal group, size
            if group:
                first = group[0]
                text = "\n".join(x.text for x in group)
                specs.append(ChunkSpec("text", first.page, group[-1].page, f"{title}\n{text}" if title != doc_name else text,
                                       title, _union([x.bbox for x in group if x.page == first.page]),
                                       needs_review=any(x.low_conf for x in group)))
            group, size = [], 0

        for l in lines:
            if group and (size + len(l.text) > MAX_TEXT_CHARS or l.page != group[-1].page):
                flush_group()
            group.append(l)
            size += len(l.text) + 1
        flush_group()

    # ---- tables
    for p in pages:
        for t in p.tables or []:
            header = t["header"]
            rows = t["rows"]
            for i in range(0, len(rows), TABLE_GROUP):
                grp = rows[i:i + TABLE_GROUP]
                rendered = []
                for r in grp:
                    rendered.append("; ".join(f"{(header[k] if k < len(header) else f'col{k+1}')}: {v}"
                                              for k, v in enumerate(r["cells"]) if v))
                text = f"{title} table (page {p.page_no}, rows {i+1}-{i+len(grp)}; columns: {' | '.join(header)})\n" + "\n".join(rendered)
                specs.append(ChunkSpec("table", p.page_no, p.page_no, text, f"{title} > table", _union([r["bbox"] for r in grp]),
                                       needs_review=any(r.get("needs_review") for r in grp)))

    # ---- invoice party summary
    summary = _summary(doc_name, doc_type, fields)
    if summary:
        text, page, bbox = summary
        specs.insert(0, ChunkSpec("summary", page, page, text, f"{doc_name} > parties and totals", bbox))
    return specs


def _summary(doc_name: str, doc_type: str | None, fields: list):
    if doc_type not in ("invoice", "credit_note", "debit_note", "registration"):
        return None
    f = {x.name: x for x in fields if x.value}
    if not f:
        return None
    if doc_type == "registration":
        parts = [f"GST registration record '{doc_name}'."]
        if "registrant_name" in f:
            parts.append(f"GST registrant (the legal entity this registration belongs to): {f['registrant_name'].value}.")
        if "trade_name" in f:
            parts.append(f"Trade name (an alias, not a separate registration): {f['trade_name'].value}.")
        if "main_activity" in f:
            parts.append(f"Main activity stated on the record: {f['main_activity'].value}.")
        if "registrant_gstin" in f:
            g = f["registrant_gstin"]
            if g.needs_review:
                parts.append(f"GSTIN of the registrant as read by OCR: '{g.value}'. This does NOT pass the 15-character GSTIN "
                             "format check, so it is probably an OCR misread and must be verified against the original "
                             "document before use; it is not confirmed.")
            else:
                parts.append(f"GSTIN of the registrant: {g.value}.")
        parts.append("This identifier belongs to the registrant named here, not to any distributor or buyer.")
        anchor = f.get("registrant_gstin") or f.get("registrant_name") or next(iter(f.values()))
        return " ".join(parts), anchor.page_no, anchor.bbox
    parts = [f"{(doc_type or 'invoice').replace('_', ' ').title()} document '{doc_name}'."]
    if "invoice_number" in f:
        parts.append(f"Document/invoice number: {f['invoice_number'].value}.")
    if "invoice_date" in f:
        parts.append(f"Date: {f['invoice_date'].value}.")
    if "vendor" in f:
        s = f"Seller / supplier (issuer of this document): {f['vendor'].value}."
        if "seller_gstin" in f:
            s += f" Seller GSTIN: {f['seller_gstin'].value}."
        parts.append(s)
    if "bill_to_name" in f:
        s = f"Bill-to party (buyer / customer): {f['bill_to_name'].value}."
        if "bill_to_gstin" in f:
            s += f" Bill-to GSTIN: {f['bill_to_gstin'].value}."
        parts.append(s)
    if "ship_to_name" in f:
        parts.append(f"Consignee / ship-to: {f['ship_to_name'].value}.")
    if "manufacturer_name" in f:
        parts.append(f"Manufacturer as stated on this document: {f['manufacturer_name'].value} "
                     "(a statement on the invoice; the manufacturer's own GSTIN is not given here unless shown above).")
    if "currency" in f:
        parts.append(f"Currency: {f['currency'].value}.")
    if "total" in f:
        parts.append(f"Printed total: {f['total'].value}.")
    anchor = f.get("vendor") or f.get("invoice_number") or next(iter(f.values()))
    return " ".join(parts), anchor.page_no, anchor.bbox
