from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import (Document, DocumentChunk, DocumentPage, ExtractedField, ExtractionWarning,
                        InvoiceLineItem, READY)
from app.services.extraction.pipeline import ExtractionOutput


def clear_derived(db: Session, doc: Document, *, include_chunks: bool = True) -> None:
    """Idempotency: derived rows are REPLACED, never appended, so a retry after partial work
    cannot duplicate output."""
    if include_chunks:
        db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))  # embeddings cascade
    for model in (DocumentPage, ExtractedField, InvoiceLineItem, ExtractionWarning):
        db.execute(delete(model).where(model.document_id == doc.id))


def persist_extraction(db: Session, doc: Document, out: ExtractionOutput) -> None:
    clear_derived(db, doc)
    for p in out.pages:
        db.add(DocumentPage(document_id=doc.id, page_no=p.page, method=p.method, text=p.text, width=p.width,
                            height=p.height, ocr_confidence=p.ocr_confidence, needs_review=p.needs_review,
                            lines=p.lines, tables=p.tables))
    for f in out.fields:
        db.add(ExtractedField(document_id=doc.id, page_no=f.page, name=f.name, value=f.value, value_type=f.value_type,
                              confidence=f.confidence, method=f.method, bbox=f.bbox, source_text=f.source_text,
                              needs_review=f.needs_review))
    for i in out.items:
        db.add(InvoiceLineItem(document_id=doc.id, page_no=i.page, row_index=i.row_index, sku=i.sku,
                               description=i.description, quantity=i.quantity, unit=i.unit, unit_price=i.unit_price,
                               amount=i.amount, extra=i.extra, bbox=i.bbox, source_text=i.source_text,
                               needs_review=i.needs_review))
    for w in out.warnings:
        db.add(ExtractionWarning(document_id=doc.id, page_no=w.page, code=w.code, severity=w.severity,
                                 message=w.message, bbox=w.bbox, source_text=w.source_text, detail=w.detail))
    doc.extraction_meta = {"totals": out.totals}
    doc.page_count = out.page_count
    doc.doc_type = out.doc_type
    doc.extraction_status = READY
