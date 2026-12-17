# Extraction and Provenance

## Pipeline (`services/extraction`, `services/ocr`)
1. **Plan** (`analyze`): open the PDF/image (magic-byte typed, page and size limits, encrypted/empty/corrupt → `PermanentError`),
   route **each page** to `native` (≥ `NATIVE_MIN_CHARS_FOR_TEXT_PAGE` characters of embedded text) or `ocr`. A mixed PDF therefore
   uses both (verified on the Cedar mixed packet: page 1 native, page 2 OCR).
2. **Words with boxes**: native → PyMuPDF words; OCR → `ocr/engine.run_ocr`: OpenCV orientation (Tesseract OSD, 90° steps),
   projection-profile deskew, denoise, CLAHE, then Tesseract (`--psm 6`) word data. An inverse transform maps every box back to the
   **original page coordinates**, so highlights line up with the file the user sees. Per-word and page mean confidence are kept.
3. **Layout** (`layout.py`): `build_lines` clusters words into rows on a tilt-compensated baseline (`_residual_slope` corrects
   residual scan tilt), splits cells on printed `|` separators or horizontal gaps; `detect_tables` finds column-aligned tables from a
   recognised header row, carries column geometry across pages for continuation tables, and keeps per-cell boxes.
4. **Parse** (`invoice.py`, deterministic rules): classify (invoice | credit_note | register | registration | agreement | other);
   extract header fields (invoice no., dates, currency, parties by **role**: seller, bill-to, ship-to, manufacturer; GSTINs; PO/original
   invoice reference; payment terms), line items (SKU, description, HSN, qty, unit, rate, tax rate, amount) and totals.
5. **Validate**: row arithmetic (`qty × rate ≈ amount`), rows vs printed subtotal, subtotal + tax + other charges vs printed total,
   GSTIN format (15 chars, state code, PAN pattern, `Z`), credit-note sign handling. Failures become **warnings**; source values are
   never altered.
6. **Persist** (`persist.py`): pages (text, lines, tables), fields, line items, warnings — in one transaction, replacing prior rows.

## Provenance (every extracted value)
`{document_id, page (1-based), bbox [x0,y0,x1,y1] in the page's units, source_text, method native|ocr|derived, confidence, needs_review}`.
- `bbox` is the union of the word boxes that produced the value (row-level for line items, cell-level for fields where available).
- `derived` marks values computed by us (e.g. `computed_total`), never presented as read from the page.
- `needs_review` is set for OCR confidence below `OCR_MIN_WORD_CONFIDENCE` (60), failed identifier checks, or rows containing
  low-confidence cells.
- Page 1-based numbering is shared with chunks and citations, so a citation's page/bbox opens the same place in the viewer.

## Truthfulness rules
- Missing ≠ zero: absent amounts are `null`; totals the document does not print are `null`, not computed-and-presented.
- Mismatches are reported with both numbers and the difference (`TOTAL_MISMATCH`, `ROW_ARITHMETIC_MISMATCH`); nothing is "fixed".
- Handwriting: Tesseract cannot read it. Low-confidence regions produce `LOW_CONFIDENCE_OCR` warnings with bbox and the (unreliable)
  source text, are excluded from structured fields, and are shown highlighted in the inspector.
- Identifiers read with errors are kept as read and flagged (`GSTIN_FORMAT_INVALID`); another document's identifier is never borrowed.
- Rotation/skew corrections are disclosed as `ORIENTATION_CORRECTED` / `SKEW_CORRECTED` (info).

## Known limits
Rules are tuned to the layouts of the supplied fixture families (tax invoices, credit notes, GST registers, notices, agreements,
registrations); unfamiliar layouts degrade to `FIELD_NOT_FOUND`/`NO_LINE_ITEMS` warnings plus searchable text, not wrong data.
No LLM-assisted gap filling and no handwriting recognition.

## Tests
`tests/test_extraction.py` (25): native/OCR routing, reconciliation, mismatch reporting, credit notes, provenance completeness,
rotated/skewed scans, tilt regression, low-confidence flags, registration GSTIN handling; evaluation E01–E05, E12.
