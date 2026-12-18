"""End-to-end smoke test of a running stack that uses a REMOTE database, then removes every row it created.

    docker compose -p pdsupabase ... exec api python -m scripts.remote_smoke --api http://localhost:8000

Registers a throwaway user/firm (random credentials, never printed), uploads one fixture through the real API, waits for the real
Celery worker to extract + index it, runs search and a chat question (real Gemini if configured), checks cache HIT, then deletes
exactly the rows belonging to that throwaway firm. Existing data is never touched.
"""
import argparse
import secrets
import sys
import time
import uuid
from pathlib import Path

import httpx
from sqlalchemy import text

from app.db.session import db_session


def cleanup(firm_id: str, email: str) -> dict:
    steps = [
        ("citations", "client_id in (select id from client_workspaces where firm_id=:f)"),
        ("chat_messages", "client_id in (select id from client_workspaces where firm_id=:f)"),
        ("chat_sessions", "firm_id=:f"),
        ("document_embeddings", "chunk_id in (select id from document_chunks where firm_id=:f)"),
        ("document_chunks", "firm_id=:f"),
        ("extraction_warnings", "document_id in (select id from documents where firm_id=:f)"),
        ("extracted_fields", "document_id in (select id from documents where firm_id=:f)"),
        ("invoice_line_items", "document_id in (select id from documents where firm_id=:f)"),
        ("document_pages", "document_id in (select id from documents where firm_id=:f)"),
        ("processing_jobs", "firm_id=:f"),
        ("documents", "firm_id=:f"),
        ("client_memberships", "firm_id=:f"),
        ("client_workspaces", "firm_id=:f"),
        ("invitations", "firm_id=:f"),
        ("firm_memberships", "firm_id=:f"),
        ("firms", "id=:f"),
    ]
    counts = {}
    from app.storage.backends import get_storage
    with db_session() as db:
        keys = [r[0] for r in db.execute(text("select storage_key from documents where firm_id=:f"), {"f": firm_id})]
        for k in keys:  # remove this run's stored originals too (object storage, if remote)
            get_storage().delete(k)
        counts["storage_objects"] = len(keys)
        for table, where in steps:
            counts[table] = db.execute(text(f"delete from {table} where {where}"), {"f": firm_id}).rowcount
        counts["users"] = db.execute(text("delete from users where email=:e"), {"e": email}).rowcount
        db.commit()
    return counts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--fixture", default="/fixtures/01_Juniper_Transit/01_steel_tax_invoice.pdf")
    a = ap.parse_args()
    tag = uuid.uuid4().hex[:8]
    email, pw = f"smoke-{tag}@example.com", secrets.token_urlsafe(18)
    http = httpx.Client(base_url=a.api, timeout=120)
    firm_id = None
    ok = True

    def check(name, cond, extra=""):
        nonlocal ok
        ok &= bool(cond)
        print(("[ok]   " if cond else "[FAIL] ") + name + (f" {extra}" if extra else ""))

    try:
        h = http.get("/api/health").json()
        check("health: database/pgvector/redis", all(v == "ok" for v in h["checks"].values()), str(h["checks"]))
        check("health: llm configured", h.get("llm_configured") is True)
        r = http.post("/api/auth/register", json={"email": email, "password": pw, "full_name": "Smoke", "firm_name": f"smoke-{tag}"})
        check("register (writes to remote DB)", r.status_code == 201)
        hdr = {"Authorization": "Bearer " + r.json()["access_token"]}
        me = http.get("/api/auth/me", headers=hdr).json()
        firm_id = me["firms"][0]["firm"]["id"]
        c = http.post("/api/clients", headers=hdr, json={"firm_id": firm_id, "name": "Smoke Client"}).json()
        p = Path(a.fixture)
        up = http.post(f"/api/clients/{c['id']}/documents/upload", headers=hdr, files=[("files", (p.name, p.read_bytes(), "application/pdf"))])
        check("upload accepted (202)", up.status_code == 202)
        doc = up.json()["results"][0]["document_id"]
        end, st = time.time() + 240, None
        while time.time() < end:
            d = http.get(f"/api/documents/{doc}", headers=hdr).json()
            st = d["status"]
            if st in ("READY", "FAILED"):
                break
            time.sleep(3)
        check("worker processed document to READY (extract + OCR/native + embed + index)", st == "READY", f"status={st}")
        e = http.get(f"/api/documents/{doc}/extraction", headers=hdr).json()
        check("extraction persisted (30 rows, reconciled)", len(e["line_items"]) == 30 and e["totals"].get("reconciled") is True)
        q = {"client_id": c["id"], "query": "What is the printed total of the invoice?"}
        s1 = http.post("/api/search", headers=hdr, json=q).json()
        s2 = http.post("/api/search", headers=hdr, json=q).json()
        check("vector+BM25 search returns evidence", len(s1["results"]) > 0)
        check("cache MISS then HIT", (s1["cache"], s2["cache"]) == ("MISS", "HIT"), f"{s1['cache']}->{s2['cache']}")
        ans = http.post("/api/chat/ask", headers=hdr, json={"client_id": c["id"], "question": q["query"]}).json()
        check("chat answer with citations", ans["found"] and ans["citations"], f"llm_status={ans['llm_status']}")
    except Exception as ex:  # noqa: BLE001
        ok = False
        print("[FAIL] exception:", type(ex).__name__, str(ex)[:200].replace(pw, "***"))
    finally:
        if firm_id:
            counts = cleanup(firm_id, email)
            print("[ok]   cleanup removed only this run's rows:", {k: v for k, v in counts.items() if v})
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
