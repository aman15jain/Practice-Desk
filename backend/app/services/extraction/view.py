import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (Document, DocumentPage, ExtractedField, ExtractionWarning, InvoiceLineItem)
from app.schemas.api import ExtractionOut, FieldOut, LineItemOut, PageOut, Provenance, WarningOut


def build_extraction_view(db: Session, doc: Document) -> ExtractionOut:
    pages = list(db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id).order_by(DocumentPage.page_no)))
    page_meta = {p.page_no: p for p in pages}
    fields_db = list(db.scalars(select(ExtractedField).where(ExtractedField.document_id == doc.id)))

    def prov(page_no, bbox, src, method, conf, review) -> Provenance:
        return Provenance(document_id=doc.id, page=page_no, bbox=bbox, source_text=src, method=method,
                          confidence=conf, needs_review=review)

    totals: dict = (doc.extraction_meta or {}).get("totals", {})
    fields: list[FieldOut] = []
    currency = None
    for f in fields_db:
        if f.name == "currency":
            currency = f.value
        fields.append(FieldOut(name=f.name, value=f.value, value_type=f.value_type,
                               provenance=prov(f.page_no, f.bbox, f.source_text, f.method, f.confidence, f.needs_review)))
    order = {n: i for i, n in enumerate(["vendor", "invoice_number", "invoice_date", "currency", "seller_name", "seller_gstin", "gstin",
                                         "bill_to_name", "bill_to_gstin", "ship_to_name", "manufacturer_name", "subtotal", "tax",
                                         "other_charge", "total"])}
    fields.sort(key=lambda x: order.get(x.name, 99))
    items = []
    for i in db.scalars(select(InvoiceLineItem).where(InvoiceLineItem.document_id == doc.id).order_by(InvoiceLineItem.row_index)):
        pm = page_meta.get(i.page_no)
        items.append(LineItemOut(row_index=i.row_index, sku=i.sku, description=i.description, quantity=i.quantity,
                                 unit=i.unit, unit_price=i.unit_price, amount=i.amount, extra=i.extra,
                                 provenance=prov(i.page_no, i.bbox, i.source_text, pm.method if pm else "native",
                                                 None, i.needs_review)))
    warnings = []
    for w in db.scalars(select(ExtractionWarning).where(ExtractionWarning.document_id == doc.id)
                        .order_by(ExtractionWarning.page_no.nulls_first(), ExtractionWarning.code)):
        pv = prov(w.page_no, w.bbox, w.source_text, page_meta[w.page_no].method if w.page_no in page_meta else "derived",
                  None, True) if w.page_no else None
        warnings.append(WarningOut(code=w.code, severity=w.severity, message=w.message, detail=w.detail, provenance=pv))
    return ExtractionOut(
        document_id=doc.id, filename=doc.original_filename, status=doc.status, doc_type=doc.doc_type,
        page_count=doc.page_count, currency=currency, fields=fields, line_items=items, totals=totals, warnings=warnings,
        pages=[PageOut(page=p.page_no, method=p.method, width=p.width, height=p.height, ocr_confidence=p.ocr_confidence,
                       needs_review=p.needs_review, text=p.text, lines=p.lines, tables=p.tables) for p in pages])
