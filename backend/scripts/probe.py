"""Developer tool: run the extraction pipeline on files and print a compact report (no DB needed).
    python -m scripts.probe /fixtures/01_Juniper_Transit/01_steel_tax_invoice.pdf [-v]"""
import sys
from pathlib import Path

from app.core.errors import PermanentError
from app.services.extraction import pipeline
from app.services.upload import detect_type


def main(paths, verbose):
    for p in paths:
        data = Path(p).read_bytes()
        print("=" * 100, "\n", Path(p).name)
        try:
            ctype = detect_type(data) or "application/pdf"
            plan = pipeline.analyze(data, ctype)
            out = pipeline.extract(data, ctype, plan)
        except PermanentError as e:
            print("FAILED:", e.code, e)
            continue
        print("pages", out.page_count, "type", out.doc_type, "routes", [r.route for r in plan.routes][:8])
        for f in out.fields:
            print(f"  field {f.name:22} = {f.value!r:40} p{f.page} {f.method} review={f.needs_review}")
        print("  items:", len(out.items), "| totals:", out.totals)
        for i in out.items[: 3 if not verbose else 100]:
            print("   ", i.row_index, i.sku, i.description, i.quantity, i.unit, i.unit_price, i.amount, i.extra)
        for w in out.warnings[: 12 if not verbose else 100]:
            print("  WARN", w.code, w.severity, w.page, w.message[:150])
        for pg in out.pages[: 1 if not verbose else 99]:
            print(f"  --- page {pg.page} [{pg.method}] conf={pg.ocr_confidence} tables={len(pg.tables)}")
            print("\n".join("  | " + l for l in pg.text.splitlines()[: 25 if not verbose else 999]))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "-v"]
    main(args, "-v" in sys.argv)
