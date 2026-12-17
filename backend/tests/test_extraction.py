"""T-EX / T-INV / T-OCR / T-PROV: extraction accuracy, table structure, provenance, OCR, honesty about uncertainty."""
from decimal import Decimal

import pytest

from app.core.errors import PermanentError
from app.services.extraction import pipeline
from tests.conftest import fixture_path, needs_tesseract
from tests.helpers import make_invoice_pdf


def run(data: bytes, ctype="application/pdf"):
    return pipeline.extract(data, ctype, pipeline.analyze(data, ctype))


def fields(out):
    return {f.name: f for f in out.fields}


def fx(rel):
    return fixture_path(rel).read_bytes()


# ------------------------------------------------------------------ synthetic: rules that must hold on ANY layout
def test_synthetic_invoice_fields_rows_and_reconciliation():
    out = run(make_invoice_pdf())
    f = fields(out)
    assert (f["vendor"].value, f["invoice_number"].value, f["invoice_date"].value, f["currency"].value) == \
           ("Zenith Traders", "ZT-9001", "2026-01-05", "INR")
    assert f["bill_to_name"].value == "Kestrel Works"
    assert [(i.description, i.quantity, i.unit_price, i.amount) for i in out.items] == [
        ("Widget A", Decimal(2), Decimal("100.00"), Decimal("200.00")),
        ("Widget B", Decimal(3), Decimal("50.00"), Decimal("150.00"))]
    assert out.totals["reconciled"] is True and out.totals["printed_total"] == "413.00"
    assert not [w for w in out.warnings if w.code == "TOTAL_MISMATCH"]


def test_total_mismatch_is_reported_and_source_values_are_not_corrected():
    out = run(make_invoice_pdf(total="999.00"))  # rows+tax = 413 but the document says 999
    w = [x for x in out.warnings if x.code == "TOTAL_MISMATCH"]
    assert w and w[0].severity == "error" and w[0].detail["printed"] == "999.00" and w[0].detail["computed"] == "413.00"
    assert fields(out)["total"].value == "999.00"                      # the printed figure is preserved
    assert out.totals["reconciled"] is False
    assert w[0].page == 1 and w[0].bbox and w[0].source_text            # warning points at the source


def test_rows_not_matching_printed_subtotal_are_flagged():
    out = run(make_invoice_pdf(subtotal="400.00", tax="72.00", total="472.00"))  # rows sum to 350
    kinds = {x.detail.get("kind") for x in out.warnings if x.code == "TOTAL_MISMATCH"}
    assert "rows_vs_subtotal" in kinds and out.totals["rows_vs_subtotal_diff"] == "-50.00"


def test_missing_values_are_null_not_zero():
    out = run(make_invoice_pdf(rows=(("Gizmo", "2", None, "80.00"), ("Gadget", None, "10.00", "10.00")), subtotal="90.00", tax="16.20", total="106.20"))
    g1, g2 = out.items
    assert g1.unit_price is None and g1.quantity == 2 and g1.amount == Decimal("80.00")
    assert g2.quantity is None and g2.unit_price == Decimal("10.00")
    assert out.totals["reconciled"] is True
    # missing header fields too
    out2 = run(make_invoice_pdf(total=None, tax=None, subtotal=None))
    f = fields(out2)
    assert f["total"].value is None and any(w.code == "TOTAL_NOT_FOUND" for w in out2.warnings)


def test_explicit_zero_is_kept_as_zero():
    out = run(make_invoice_pdf(rows=(("Free sample", "1", "0.00", "0.00"), ("Paid", "1", "5.00", "5.00")), subtotal="5.00", tax="0.90", total="5.90"))
    assert out.items[0].amount == Decimal("0.00") and out.items[0].amount is not None


def test_row_arithmetic_mismatch_is_flagged_not_fixed():
    out = run(make_invoice_pdf(rows=(("Widget", "2", "100.00", "250.00"),), subtotal="250.00", tax="45.00", total="295.00"))
    w = [x for x in out.warnings if x.code == "ROW_ARITHMETIC_MISMATCH"]
    assert w and out.items[0].amount == Decimal("250.00") and w[0].detail["computed"] == "200.00"


def test_every_field_and_row_has_page_bbox_and_source_text():
    out = run(make_invoice_pdf())
    for f in out.fields:
        if f.value is not None and f.method != "derived":
            assert f.page >= 1 and f.bbox and len(f.bbox) == 4 and f.source_text, f.name
    for i in out.items:
        assert i.page == 1 and i.bbox and i.source_text


def test_negative_amounts_and_parentheses_parse_as_credits():
    from app.services.extraction.invoice import parse_amount
    assert parse_amount("-1,234.50") == Decimal("-1234.50") and parse_amount("(500.00)") == Decimal("-500.00")
    assert parse_amount("") is None and parse_amount("abc") is None and parse_amount(None) is None
    assert parse_amount("INR 1,000.00") == Decimal("1000.00")


def test_malformed_and_unsupported_inputs_fail_with_clear_codes():
    for data, code in ((fx("04_OCR_And_Recovery/corrupted_invoice_expected_failure.pdf"), "corrupt_pdf"), (b"%PDF-1.7\n%%EOF", "corrupt_pdf")):
        with pytest.raises(PermanentError) as e:
            pipeline.analyze(data, "application/pdf")
        assert e.value.code == code
    with pytest.raises(PermanentError) as e:
        pipeline.analyze(b"\x89PNG\r\n\x1a\nnot really a png", "image/png")
    assert e.value.code == "unreadable_image"


def test_page_limit_is_enforced(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "max_pages_per_document", 10)
    with pytest.raises(PermanentError) as e:
        pipeline.analyze(fx("03_Cedar_Fulfilment/02_vendor_agreement_24_pages.pdf"), "application/pdf")
    assert e.value.code == "too_many_pages" and "24 pages" in str(e.value)


# ------------------------------------------------------------------ demo fixtures (oracles read from the documents, not coded in the app)
def test_native_steel_invoice_structure_and_totals():
    out = run(fx("01_Juniper_Transit/01_steel_tax_invoice.pdf"))
    f = fields(out)
    assert out.doc_type == "invoice" and out.page_count == 2
    assert f["vendor"].value == "Northforge Steelworks" and f["invoice_number"].value == "NST-441"
    assert f["invoice_date"].value == "2026-12-02" and f["currency"].value == "INR"
    assert f["seller_gstin"].value == "05DEMOX0441J1ZX" and f["manufacturer_name"].value == "Northforge Steelworks"
    assert f["bill_to_name"].value == "Juniper Transit"
    assert len(out.items) == 30 and out.items[0].sku == "NST-001" and out.items[0].quantity == 45 and out.items[0].unit == "KG"
    assert out.items[0].unit_price == Decimal("94.00") and out.items[0].amount == Decimal("4230.00")
    assert {i.page for i in out.items} == {1, 2}                       # rows continue across the page break
    assert out.totals["printed_subtotal"] == "95260.00" and out.totals["printed_total"] == "112406.80"


def test_text_invoice_with_handling_charge_reconciles():
    out = run(fx("04_OCR_And_Recovery/01_text_invoice.pdf"))
    f = fields(out)
    assert f["vendor"].value == "Northbay Supplies" and f["invoice_number"].value == "JT-2026-014"
    assert f["invoice_date"].value == "2026-12-02" and f["currency"].value == "INR" and f["bill_to_name"].value == "Juniper Transit"
    assert [(i.description, i.quantity, i.unit_price, i.amount) for i in out.items][0] == ("Dock labels", Decimal(3), Decimal("1240.00"), Decimal("3720.00"))
    assert len(out.items) == 3 and out.totals["printed_subtotal"] == "11590.00" and out.totals["other_charges_total"] == "300.00"
    assert out.totals["printed_total"] == "11890.00" and out.totals["reconciled"] is True


def test_meridian_distributor_invoice_keeps_party_roles_apart():
    out = run(fx("02_Meridian_Venue_Works/01_steel_distributor_invoice.pdf"))
    f = fields(out)
    assert f["vendor"].value == "Rivetlane Metals Distribution"
    assert f["manufacturer_name"].value == "Arcbeam Rolling Works"        # stated on the invoice
    assert f["bill_to_name"].value == "Meridian Venue Works"
    assert "manufacturer_gstin" not in f                                   # never inferred from the distributor's GSTIN


def test_credit_note_is_classified_and_negative_amounts_kept():
    out = run(fx("02_Meridian_Venue_Works/02_credit_note_with_original_reference.pdf"))
    assert out.doc_type == "credit_note"
    assert any((i.amount or 0) < 0 for i in out.items) or any((Decimal(f.value) < 0) for f in out.fields if f.name in ("subtotal", "total") and f.value)


def test_gst_register_173_rows_across_pages_with_header_relationship():
    out = run(fx("02_Meridian_Venue_Works/04_GST_sectionwise_invoice_register.pdf"))
    assert out.doc_type == "register" and out.page_count == 7
    rows = [r for pg in out.pages for t in pg.tables for r in t["rows"]]
    assert len(rows) == 173, len(rows)
    hdr = out.pages[0].tables[0]["header"]
    assert "Document no." in hdr and "Taxable INR" in hdr and "GSTIN sample" in hdr
    first = dict(zip(hdr, out.pages[0].tables[0]["rows"][0]["cells"]))
    assert first["Document no."] == "MVW-0514" and first["Taxable INR"] == "1,158.00" and first["Tax INR"] == "208.44"
    assert not [w for w in out.warnings if w.code == "ROW_COUNT_MISMATCH"]
    assert any(c["cells"][hdr.index("Gross INR")].startswith("-") for pg in out.pages for t in pg.tables for c in t["rows"])  # credits are negative


def test_agreement_extracts_24_pages_in_order_with_clause_text():
    out = run(fx("03_Cedar_Fulfilment/02_vendor_agreement_24_pages.pdf"))
    assert out.page_count == 24 and [p.page for p in out.pages] == list(range(1, 25)) and all(p.method == "native" for p in out.pages)
    flat = " ".join(out.pages[12].text.split())  # a line wrap sits inside "within 14 / calendar days"
    assert "13.2 Operative requirement" in flat and "14 calendar days" in flat


def test_ocr_not_used_for_digital_pdfs():
    plan = pipeline.analyze(fx("01_Juniper_Transit/01_steel_tax_invoice.pdf"), "application/pdf")
    assert not plan.needs_ocr


def test_mixed_pdf_routes_pages_individually():
    plan = pipeline.analyze(fx("03_Cedar_Fulfilment/03_mixed_packet_handwritten_receiving_log.pdf"), "application/pdf")
    assert [r.route for r in plan.routes] == ["native", "ocr"]


# ------------------------------------------------------------------ OCR (needs the tesseract binary: skipped, not passed, when absent)
@needs_tesseract
def test_scanned_invoice_png_is_read_with_provenance():
    data = fx("04_OCR_And_Recovery/03_scanned_invoice.png")
    out = run(data, "image/png")
    f = fields(out)
    assert out.pages[0].method == "ocr" and out.pages[0].ocr_confidence > 60 and out.pages[0].width > 0
    assert f["vendor"].value == "Quartz Paper Co." and f["bill_to_name"].value == "Pine Studio"
    assert f["invoice_date"].value == "2026-12-04" and f["currency"].value == "INR"
    assert [(i.description, i.quantity, i.unit_price, i.amount) for i in out.items][0] == \
           ("Receipt rolls", Decimal(12), Decimal("180.00"), Decimal("2160.00"))
    assert f["invoice_number"].value is None                             # not on the page: null, not guessed
    # the printed total (3,250.00) disagrees with the rows (3,240.00): reported, rows/total not altered
    assert f["total"].value == "3250.00" and out.totals["rows_sum"] == "3240.00" and out.totals["reconciled"] is False
    mm = [w for w in out.warnings if w.code == "TOTAL_MISMATCH"]
    assert mm and mm[0].detail["difference"] in ("-10.00", "10.00") and mm[0].bbox and mm[0].page == 1
    # the handwritten note is represented as a flagged low-confidence region, never as structured data
    hand = [w for w in out.warnings if w.code == "LOW_CONFIDENCE_OCR"]
    assert hand and all(w.bbox and w.source_text for w in hand)
    for fld in out.fields:
        if fld.value and fld.method == "ocr":
            assert fld.bbox and fld.page == 1 and fld.source_text


@needs_tesseract
def test_rotated_jpeg_is_corrected_and_matches_upright_png_content():
    up = run(fx("04_OCR_And_Recovery/timber_invoice_handwritten_page.png"), "image/png")
    rot = run(fx("04_OCR_And_Recovery/timber_invoice_handwritten_rotated.jpg"), "image/jpeg")
    a = {t for t in " ".join(p.text for p in up.pages).lower().split() if len(t) > 4}
    b = {t for t in " ".join(p.text for p in rot.pages).lower().split() if len(t) > 4}
    assert len(a & b) / max(len(a), 1) > 0.5, (len(a), len(b), len(a & b))


@needs_tesseract
def test_low_confidence_regions_are_flagged_for_review_not_guessed():
    out = run(fx("01_Juniper_Transit/02_timber_handwritten_scan.pdf"))
    assert all(p.method == "ocr" for p in out.pages)
    flagged = [w for w in out.warnings if w.code in ("LOW_CONFIDENCE_OCR", "PAGE_NEEDS_REVIEW", "LOW_CONFIDENCE_ROW")]
    assert flagged, "handwriting/poor scans must surface review flags"
    for w in flagged:
        if w.code == "LOW_CONFIDENCE_OCR" and w.bbox:
            assert w.page in (1, 2) and w.source_text


@needs_tesseract
def test_mixed_packet_page_two_is_ocr_and_page_one_native():
    out = run(fx("03_Cedar_Fulfilment/03_mixed_packet_handwritten_receiving_log.pdf"))
    assert [p.method for p in out.pages] == ["native", "ocr"]


@needs_tesseract
def test_manufacturer_registration_scan_registrant_and_uncertain_gstin_is_flagged_not_repaired():
    out = run(fx("02_Meridian_Venue_Works/03_manufacturer_registration_scan.pdf"))
    f = fields(out)
    assert out.pages[0].method == "ocr" and out.doc_type == "registration"
    assert f["registrant_name"].value == "Arcbeam Rolling Works" and f["registrant_name"].bbox
    g = f["registrant_gstin"]
    from app.services.extraction.invoice import GSTIN_RE
    if not GSTIN_RE.match(g.value.upper()):                      # OCR misread => must be flagged for review, never "fixed"
        assert g.needs_review and "format check FAILED" in g.source_text
        assert any(w.code == "GSTIN_FORMAT_INVALID" and w.bbox for w in out.warnings)
    assert "05DEMOX0071R1ZX" not in (g.value or "")             # never borrows the distributor's GSTIN


@needs_tesseract
def test_scanned_timber_invoice_keeps_all_rows_despite_residual_scan_tilt():
    """Regression: a residual tilt after deskew used to split each page-1 row in two, silently dropping 16 of 24 rows.
    Now every row is read, rows sum to the printed subtotal, and ONLY the intentional -75.00 discrepancy remains."""
    out = run(fx("01_Juniper_Transit/02_timber_handwritten_scan.pdf"))
    assert len(out.items) == 24
    t = out.totals
    assert t["rows_sum"] == t["printed_subtotal"] == "232036.00"
    assert t["total_diff"] == "-75.00" and t["printed_total"] == "273877.48"
    mm = [w for w in out.warnings if w.code == "TOTAL_MISMATCH"]
    assert len(mm) == 1 and mm[0].detail["kind"] == "components_vs_total"


def test_residual_slope_ignores_clean_pages():
    from app.services.extraction.layout import W, _residual_slope
    words = [W(10 + 60 * c, 100 + 40 * r, 60 + 60 * c, 120 + 40 * r, "x", 99.0) for r in range(8) for c in range(20)]
    assert _residual_slope(words, 20.0) == 0.0
    tilted = [W(w.x0, w.y0 + 0.02 * w.x0, w.x1, w.y1 + 0.02 * w.x0, "x", 99.0) for w in words]
    assert abs(_residual_slope(tilted, 20.0) - 0.02) < 0.003
