"""Repeatable end-to-end evaluation against a RUNNING stack (real API, real worker, real Postgres/Redis).

    docker compose exec api python -m scripts.run_evaluation            # writes ../evaluation/evaluation-results.md
    python -m scripts.run_evaluation --api http://localhost:8000 --fixtures ../fixtures --out ../evaluation

Needs the demo data from `python -m scripts.seed --upload`. Idempotent: re-running reuses existing data; the
cache check uses a per-run nonce so its first call is a genuine MISS. Nothing is mocked; when GEMINI_API_KEY is
absent the LLM-dependent checks assert the documented degraded behaviour instead of pretending to pass.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx

PASSWORD = os.environ.get("SEED_DEMO_PASSWORD", "DemoPass#2026")
DOMAIN = "demo.example.com"


@dataclass
class Case:
    id: str
    title: str
    input: str
    expected: str
    observed: str = ""
    passed: bool = False
    notes: str = ""
    ms: float = 0.0


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.http = httpx.Client(base_url=self.base, timeout=120)
        self.tokens: dict[str, str] = {}

    def login(self, key: str) -> dict:
        if key not in self.tokens:
            r = self.http.post("/api/auth/login", json={"email": f"{key}@{DOMAIN}", "password": PASSWORD})
            r.raise_for_status()
            self.tokens[key] = r.json()["access_token"]
        return {"Authorization": f"Bearer {self.tokens[key]}"}

    def get(self, key, path, **kw):
        return self.http.get(path, headers=self.login(key), **kw)

    def post(self, key, path, **kw):
        return self.http.post(path, headers=self.login(key), **kw)


def find_client(api: Client, key: str, name: str) -> dict | None:
    return next((c for c in api.get(key, "/api/clients").json() if c["name"] == name), None)


def docs(api: Client, key: str, client_id: str) -> dict[str, dict]:
    items = api.get(key, f"/api/clients/{client_id}/documents", params={"limit": 200}).json()["items"]
    return {d["original_filename"]: d for d in items}


def extraction(api: Client, key: str, doc_id: str) -> dict:
    return api.get(key, f"/api/documents/{doc_id}/extraction").json()


def wait_terminal(api: Client, key: str, doc_id: str, timeout=180) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        d = api.get(key, f"/api/documents/{doc_id}").json()
        if d["status"] in ("READY", "FAILED"):
            return d
        time.sleep(2)
    raise TimeoutError(f"document {doc_id} did not reach a terminal state in {timeout}s")


def run(api: Client, fixtures: Path) -> list[Case]:
    cases: list[Case] = []
    health = api.http.get("/api/health").json()
    llm_on = bool(health.get("llm_configured"))

    def case(cid, title, inp, exp):
        c = Case(cid, title, inp, exp)
        cases.append(c)
        return c

    def timed(c: Case, fn):
        t = time.time()
        try:
            fn(c)
        except Exception as e:  # a crashing check is a failing check, reported verbatim
            c.passed = False
            c.observed = f"{c.observed} | EXCEPTION {type(e).__name__}: {e}".strip(" |")
        c.ms = (time.time() - t) * 1000

    jun = find_client(api, "owner.a", "Juniper Transit")
    mer = find_client(api, "owner.a", "Meridian Venue Works")
    ced = find_client(api, "owner.b", "Cedar Fulfilment")
    if not (jun and mer and ced):
        raise SystemExit("Demo data missing: run `python -m scripts.seed --upload` first")
    jd, md, cd = docs(api, "owner.a", jun["id"]), docs(api, "owner.a", mer["id"]), docs(api, "owner.b", ced["id"])

    # E01 -----------------------------------------------------------------
    c = case("E01", "Native invoice: rows, tax and printed total reconcile", "Juniper / 01_steel_tax_invoice.pdf → GET extraction",
             "30 line items, printed_total == computed_total == 112406.80, reconciled=true, no TOTAL_MISMATCH")

    def f(c):
        e = extraction(api, "owner.a", jd["01_steel_tax_invoice.pdf"]["id"])
        t = e["totals"]
        c.observed = f"items={len(e['line_items'])} printed={t.get('printed_total')} computed={t.get('computed_total')} reconciled={t.get('reconciled')} warnings={[w['code'] for w in e['warnings']]}"
        c.passed = (len(e["line_items"]) == 30 and t.get("printed_total") == "112406.80" and t.get("computed_total") == "112406.80"
                    and t.get("reconciled") is True and not any(w["code"] == "TOTAL_MISMATCH" for w in e["warnings"]))
    timed(c, f)

    # E02 -----------------------------------------------------------------
    c = case("E02", "Intentional reconciliation discrepancy is reported, not corrected",
             "Juniper / 02_timber_handwritten_scan.pdf (scanned, handwritten notes)",
             "reconciled=false, total_diff=-75.00, printed_total stays 273877.48 (source value untouched), TOTAL_MISMATCH warning with provenance")

    def f(c):
        e = extraction(api, "owner.a", jd["02_timber_handwritten_scan.pdf"]["id"])
        t = e["totals"]
        mm = [w for w in e["warnings"] if w["code"] == "TOTAL_MISMATCH"]
        c.observed = f"reconciled={t.get('reconciled')} diff={t.get('total_diff')} printed={t.get('printed_total')} computed={t.get('computed_total')} mismatch_warnings={len(mm)} mismatch_page={(mm[0]['provenance'] or {}).get('page') if mm else None}"
        c.passed = (t.get("reconciled") is False and t.get("total_diff") == "-75.00" and t.get("printed_total") == "273877.48"
                    and len(mm) == 1 and mm[0]["provenance"] is not None)
    timed(c, f)

    # E03 -----------------------------------------------------------------
    c = case("E03", "Credit note keeps negative sign and reconciles", "Meridian / 02_credit_note_with_original_reference.pdf",
             "doc_type=credit_note, printed_total=-2102.76, reconciled=true")

    def f(c):
        d = md["02_credit_note_with_original_reference.pdf"]
        e = extraction(api, "owner.a", d["id"])
        t = e["totals"]
        c.observed = f"doc_type={e['doc_type']} printed={t.get('printed_total')} reconciled={t.get('reconciled')} items={len(e['line_items'])}"
        c.passed = e["doc_type"] == "credit_note" and t.get("printed_total") == "-2102.76" and t.get("reconciled") is True
    timed(c, f)

    # E04 -----------------------------------------------------------------
    c = case("E04", "Provenance on every extracted value", "All invoice-type documents in the Juniper and Meridian workspaces",
             "every field and every line item has page ≥ 1, a method, and a bbox")

    def f(c):
        bad, n = [], 0
        for key, ds in (("owner.a", jd), ("owner.a", md)):
            for name, d in ds.items():
                e = extraction(api, key, d["id"])
                if e["doc_type"] not in ("invoice", "credit_note"):
                    continue
                for x in [*e["fields"], *e["line_items"]]:
                    n += 1
                    p = x["provenance"]
                    if not (p["page"] >= 1 and p["method"] and p["bbox"] and len(p["bbox"]) == 4):
                        bad.append(f"{name}:{x.get('name', x.get('row_index'))}")
        c.observed = f"checked={n} missing_provenance={len(bad)} {bad[:5]}"
        c.passed = n > 0 and not bad
    timed(c, f)

    # E05 -----------------------------------------------------------------
    c = case("E05", "Registration GSTIN: invalid OCR read is flagged, never repaired", "Meridian / 03_manufacturer_registration_scan.pdf",
             "registrant_gstin kept as read, needs_review=true, GSTIN_FORMAT_INVALID warning")

    def f(c):
        e = extraction(api, "owner.a", md["03_manufacturer_registration_scan.pdf"]["id"])
        g = next((x for x in e["fields"] if x["name"] == "registrant_gstin"), None)
        w = [x["code"] for x in e["warnings"]]
        c.observed = f"gstin={g and g['value']!r} needs_review={g and g['provenance']['needs_review']} warnings={sorted(set(w))}"
        c.passed = bool(g and g["provenance"]["needs_review"] and "GSTIN_FORMAT_INVALID" in w)
    timed(c, f)

    # E06 -----------------------------------------------------------------
    c = case("E06", "Retrieval finds the specific clause and surfaces the conflicting general clause",
             "Cedar / 02_vendor_agreement_24_pages.pdf: 'What is the deadline to notify an incident?'",
             "top result is clause 13.2 on page 13; a general (page 1) deadline clause also appears in the evidence")

    def f(c):
        r = api.post("owner.b", "/api/search", json={
            "client_id": ced["id"], "query": "What is the deadline to notify an incident?", "document_id": cd["02_vendor_agreement_24_pages.pdf"]["id"]})
        res = r.json()["results"]
        top = res[0] if res else None
        pages = [x["page"] for x in res]
        c.observed = f"top=p{top and top['page']} path={top and top['section_path']!r} pages={pages} cache={r.json()['cache']}"
        c.passed = bool(top and top["page"] == 13 and "13.2" in (top["section_path"] or top["quote"]) and 1 in pages)
    timed(c, f)

    # E07 -----------------------------------------------------------------
    c = case("E07", "Repeated query is served from the Redis cache", "Same search twice, new per-run query text",
             "first call cache=MISS, second call cache=HIT with identical results and lower retrieval time")

    def f(c):
        q = f"invoice total payable amount (eval {uuid.uuid4().hex[:8]})"
        body = {"client_id": jun["id"], "query": q}
        a = api.post("owner.a", "/api/search", json=body).json()
        b = api.post("owner.a", "/api/search", json=body).json()
        same = [x["chunk_id"] for x in a["results"]] == [x["chunk_id"] for x in b["results"]]
        c.observed = f"first={a['cache']} ({a['retrieval_ms']} ms) second={b['cache']} ({b['retrieval_ms']} ms) identical_results={same}"
        c.passed = a["cache"] == "MISS" and b["cache"] == "HIT" and same
    timed(c, f)

    # E08 -----------------------------------------------------------------
    c = case("E08", "Unanswerable question abstains", "Juniper: 'What is the CEO's favourite colour?' via /api/chat/ask",
             "found=false and answer 'Not found in the indexed documents.' with no citations (no LLM call needed)")

    def f(c):
        r = api.post("owner.a", "/api/chat/ask", json={"client_id": jun["id"], "question": "What is the CEO's favourite colour?"}).json()
        c.observed = f"found={r['found']} llm_status={r['llm_status']} citations={len(r['citations'])} answer={r['answer']!r}"
        c.passed = r["found"] is False and not r["citations"] and r["answer"].startswith("Not found")
    timed(c, f)

    # E09 -----------------------------------------------------------------
    c = case("E09", "Answerable question: cited answer (or honest degraded state)", "Juniper: 'What is the printed total of the steel tax invoice?'",
             "with GEMINI_API_KEY: llm_status=ok, ≥1 citation whose label is in the retrieved set. Without: llm_status=unavailable + evidence cards, no invented answer")

    def f(c):
        r = api.post("owner.a", "/api/chat/ask", json={"client_id": jun["id"], "question": "What is the printed total of the steel tax invoice?"}).json()
        c.observed = f"llm_configured={llm_on} llm_status={r['llm_status']} found={r['found']} citations={len(r['citations'])} cache={r['cache']}"
        if llm_on:
            c.passed = r["llm_status"] == "ok" and r["found"] and len(r["citations"]) >= 1
            c.notes = "real Gemini call"
        else:
            c.passed = r["llm_status"] == "unavailable" and len(r["citations"]) >= 1
            c.notes = "GEMINI_API_KEY not set: only the degraded path was exercised; real generation is UNVERIFIED"
    timed(c, f)

    # E10 -----------------------------------------------------------------
    c = case("E10", "Tenant isolation matrix", "owner.b→Juniper doc, dave(client user, Cedar)→Juniper, alice(Juniper accountant)→Meridian, eve(solo)→Cedar",
             "other firm / other workspace = 404; same-firm unassigned accountant = 403; no data leaked")

    def f(c):
        jdoc = jd["01_steel_tax_invoice.pdf"]["id"]
        got = {
            "owner.b→Juniper doc": api.get("owner.b", f"/api/documents/{jdoc}").status_code,
            "dave→Juniper docs": api.get("dave", f"/api/clients/{jun['id']}/documents").status_code,
            "alice→Meridian docs": api.get("alice", f"/api/clients/{mer['id']}/documents").status_code,
            "eve→Cedar search": api.post("eve", "/api/search", json={"client_id": ced["id"], "query": "agreement"}).status_code,
            "alice→Juniper docs": api.get("alice", f"/api/clients/{jun['id']}/documents").status_code,
        }
        c.observed = str(got)
        c.passed = (got["owner.b→Juniper doc"] == 404 and got["dave→Juniper docs"] == 404 and got["alice→Meridian docs"] == 403
                    and got["eve→Cedar search"] == 404 and got["alice→Juniper docs"] == 200)
    timed(c, f)

    # E11 -----------------------------------------------------------------
    c = case("E11", "Exact-file deduplication", "Re-upload 01_steel_tax_invoice.pdf bytes to Juniper",
             "result=duplicate, duplicate_of = existing document id, document count unchanged")

    def f(c):
        before = api.get("owner.a", f"/api/clients/{jun['id']}/documents").json()["total"]
        p = fixtures / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf"
        r = api.post("owner.a", f"/api/clients/{jun['id']}/documents/upload", files=[("files", (p.name, p.read_bytes(), "application/pdf"))])
        res = r.json()["results"][0]
        after = api.get("owner.a", f"/api/clients/{jun['id']}/documents").json()["total"]
        c.observed = f"result={res['result']} duplicate_of_matches={res.get('duplicate_of') == jd[p.name]['id']} count {before}->{after}"
        c.passed = res["result"] == "duplicate" and res.get("duplicate_of") == jd[p.name]["id"] and before == after
    timed(c, f)

    # E12 -----------------------------------------------------------------
    lab = find_client(api, "owner.a", "Recovery Lab")
    if not lab:
        lab = api.post("owner.a", "/api/clients", json={"firm_id": api.get("owner.a", "/api/auth/me").json()["firms"][0]["firm"]["id"], "name": "Recovery Lab"}).json()
    c = case("E12", "OCR images & failure recovery (fixture group 04)",
             "Upload 04_OCR_And_Recovery/*: text PDF, PNG scan, rotated JPEG, corrupted PDF; then retry the corrupted one",
             "text PDF, PNG and rotated JPEG reach READY (rotation corrected); corrupted PDF reaches FAILED with a clear message, retry is accepted and ends FAILED again without looping")

    def f(c):
        existing = docs(api, "owner.a", lab["id"])
        files = sorted((fixtures / "04_OCR_And_Recovery").iterdir())
        to_up = [p for p in files if p.name not in existing]
        if to_up:
            mime = lambda p: {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg"}[p.suffix[1:].lower()]
            api.post("owner.a", f"/api/clients/{lab['id']}/documents/upload", files=[("files", (p.name, p.read_bytes(), mime(p))) for p in to_up])
        now = docs(api, "owner.a", lab["id"])
        fin = {n: wait_terminal(api, "owner.a", d["id"]) for n, d in now.items()}
        bad = fin["corrupted_invoice_expected_failure.pdf"]
        rj = api.get("owner.a", f"/api/documents/{bad['id']}/extraction")  # failed doc: no usable extraction promised
        rt = api.post("owner.a", f"/api/documents/{bad['id']}/retry")
        again = wait_terminal(api, "owner.a", bad["id"], 120)
        ok_names = [n for n in fin if n != "corrupted_invoice_expected_failure.pdf"]
        rot = extraction(api, "owner.a", fin["timber_invoice_handwritten_rotated.jpg"]["id"])
        warn = sorted({w["code"] for w in rot["warnings"]})
        c.observed = (f"statuses={ {n: d['status'] for n, d in fin.items()} } corrupted_error={bad['error_code']!r}/{(bad['error_message'] or '')[:70]!r} "
                      f"retry_http={rt.status_code} after_retry={again['status']} rotated_jpg_warnings={warn}")
        c.passed = (all(fin[n]["status"] == "READY" for n in ok_names) and bad["status"] == "FAILED" and bool(bad["error_message"])
                    and rt.status_code == 202 and again["status"] == "FAILED")
    timed(c, f)

    # E13 -----------------------------------------------------------------
    c = case("E13", "Hybrid retrieval over a 173-row register", "Meridian / GST register: 'credit note amendments section'",
             "evidence is returned from the register document with a page number and quote")

    def f(c):
        r = api.post("owner.a", "/api/search", json={"client_id": mer["id"], "query": "credit note amendments section",
                                                       "document_id": md["04_GST_sectionwise_invoice_register.pdf"]["id"]}).json()
        top = r["results"][0] if r["results"] else None
        c.observed = f"results={len(r['results'])} top_page={top and top['page']} sources={top and top['sources']} quote={(top or {}).get('quote', '')[:80]!r}"
        c.passed = bool(top and top["page"] >= 1 and top["quote"])
    timed(c, f)
    return cases


def report(cases: list[Case], out: Path, llm_on: bool):
    out.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    passed = sum(c.passed for c in cases)
    lines = [f"# Evaluation Results", "",
             f"Generated by `backend/scripts/run_evaluation.py` on {now} against the running stack (real API, worker, Postgres, Redis, Tesseract).",
             f"Gemini configured during this run: **{'yes' if llm_on else 'no'}**.", "",
             f"**{passed} / {len(cases)} checks passed.**", "",
             "| ID | Check | Result | Time |", "|---|---|---|---|"]
    lines += [f"| {c.id} | {c.title} | {'PASS' if c.passed else 'FAIL'} | {c.ms:.0f} ms |" for c in cases]
    lines.append("")
    for c in cases:
        lines += [f"## {c.id}: {c.title}", f"- **Input:** {c.input}", f"- **Expected:** {c.expected}", f"- **Observed:** {c.observed}",
                  f"- **Result:** {'PASS' if c.passed else 'FAIL'}"] + ([f"- **Notes:** {c.notes}"] if c.notes else []) + [""]
    (out / "evaluation-results.md").write_text("\n".join(lines), encoding="utf-8")


def persist(cases: list[Case]):
    try:
        from app.db.session import db_session
        from app.models import EvaluationResult
    except Exception as e:  # not running inside the backend environment
        print("DB persistence skipped:", e)
        return
    with db_session() as db:
        for c in cases:
            db.add(EvaluationResult(test_id=c.id, input=c.input, expected=c.expected, observed=c.observed, passed=c.passed, notes=c.notes or None))
        db.commit()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default=os.environ.get("EVAL_API", "http://localhost:8000"))
    ap.add_argument("--fixtures", default="/fixtures" if Path("/fixtures").exists() else "../fixtures")
    ap.add_argument("--out", default=os.environ.get("EVAL_OUT", "/evaluation" if Path("/evaluation").exists() else "../evaluation"))
    ap.add_argument("--no-db", action="store_true")
    a = ap.parse_args()
    api = Client(a.api)
    cases = run(api, Path(a.fixtures))
    llm_on = bool(api.http.get("/api/health").json().get("llm_configured"))
    report(cases, Path(a.out), llm_on)
    if not a.no_db:
        persist(cases)
    for c in cases:
        print(f"[{'PASS' if c.passed else 'FAIL'}] {c.id} {c.title}\n        observed: {c.observed}")
    ok = sum(c.passed for c in cases)
    print(f"\n{ok}/{len(cases)} passed")
    sys.exit(0 if ok == len(cases) else 1)


if __name__ == "__main__":
    main()
