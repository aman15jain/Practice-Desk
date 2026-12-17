# Citation Mapping

## Chain from answer to pixels
```
LLM claim ──evidence labels [E2,E5]──► retrieved Evidence list (this request) ──► citation {label, document_id, page, bbox, quote, section_path}
                                                                              ──► UI: open /documents/{id}/file, jump to `page`, draw `bbox`
```
1. **Chunk creation**: every chunk stores `page_no` (1-based), `bbox` (union of the source line/row boxes, page units), `section_path`
   and the text. For OCR pages the boxes were mapped back to original-page coordinates at extraction time.
2. **Retrieval**: `Evidence` copies those fields and adds `score` and `sources`.
3. **Answer**: the model refers to evidence only by label. `answer.py` drops unknown labels, orders used labels, and builds
   `CitationOut` from the retrieved evidence — the quote, page and bbox shown to the user are the stored ones, never model text.
4. **Persistence**: assistant messages store citations in `citations` (`message_id, client_id, document_id, chunk_id, page_no, bbox,
   quote, evidence_label`), so history re-renders identically.
5. **UI**: a citation chip opens the document viewer (pdf.js canvas for PDFs, `<img>` for images) on `page` with a
   `position:absolute` overlay at `bbox / page size` (percentages, so it is zoom-independent). Page size comes from
   `extraction.pages[].width/height`. Access to the file goes through the authorised `/documents/{id}/file` endpoint, so a citation
   to another tenant's document cannot be opened (tested).

## Edge cases
- `bbox` null (e.g. chunk spans pages): page opens without a highlight.
- Multi-row table chunks: bbox is the union of the rows' boxes.
- Evidence flagged `needs_review` (low-confidence OCR) remains visible; the UI shows the review badge in the inspector.
- Abstentions and `unavailable` states return no fabricated citations.
