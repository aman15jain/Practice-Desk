"""T-UP / T-DUP: validation, limits, immediate acknowledgement, content-hash deduplication."""
import hashlib
import io
import uuid

import pytest
from PIL import Image

from tests.conftest import fixture_path


def _png() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(b, "PNG")
    return b.getvalue()


def _jpg() -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(b, "JPEG")
    return b.getvalue()


def test_upload_returns_immediately_with_ids_and_queues(api, world, sent):
    o = world.signup("Up Owner", firm="Up Firm")
    c = world.client(o, "Up Client")
    r = world.upload(o, c["id"], b"%PDF-1.4 hello", names=["a.pdf"])
    assert r.status_code == 202
    res = r.json()["results"][0]
    assert res["result"] == "accepted" and res["status"] == "QUEUED" and res["document_id"] and res["job_id"]
    assert [m[0].rsplit(".", 1)[1] for m in sent] == ["extract_document"]
    d = api.get(f"/api/documents/{res['document_id']}", headers=o["h"]).json()
    assert d["status"] == "QUEUED" and d["extraction_status"] == "QUEUED" and d["indexing_status"] == "QUEUED"
    assert d["sha256"] == hashlib.sha256(b"%PDF-1.4 hello").hexdigest()


def test_accepts_pdf_png_jpeg_and_rejects_others_with_clear_messages(api, world, sent):
    o = world.signup("Type Owner", firm="Type Firm")
    c = world.client(o, "Type Client")
    ok = world.upload(o, c["id"], b"%PDF-1.4 x", _png(), _jpg(), names=["a.pdf", "b.png", "c.jpg"]).json()["results"]
    assert [x["result"] for x in ok] == ["accepted"] * 3
    bad = world.upload(o, c["id"], b"just text, not a pdf", names=["notes.pdf"])
    assert bad.status_code == 422
    r = bad.json()["results"][0]
    assert r["result"] == "rejected" and r["code"] == "unsupported_type" and "PDF, PNG or JPEG" in r["message"]
    # an .exe disguised with a .pdf name is judged by its bytes
    exe = world.upload(o, c["id"], b"MZ\x90\x00 fake exe", names=["invoice.pdf"]).json()["results"][0]
    assert exe["code"] == "unsupported_type"
    empty = world.upload(o, c["id"], b"", names=["empty.pdf"]).json()["results"][0]
    assert empty["code"] == "empty_file"


def test_oversized_file_rejected(api, world, sent, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)  # any byte is too many
    o = world.signup("Big Owner", firm="Big Firm")
    c = world.client(o, "Big Client")
    r = world.upload(o, c["id"], b"%PDF-1.4 " + b"x" * 100, names=["big.pdf"])
    assert r.status_code == 422 and r.json()["results"][0]["code"] == "too_large"


def test_filename_is_sanitised_and_never_used_as_storage_key(api, world, sent):
    o = world.signup("Path Owner", firm="Path Firm")
    c = world.client(o, "Path Client")
    res = world.upload(o, c["id"], b"%PDF-1.4 traversal", names=["../../etc/passwd.pdf"]).json()["results"][0]
    d = api.get(f"/api/documents/{res['document_id']}", headers=o["h"]).json()
    assert "/" not in d["original_filename"] and ".." not in d["original_filename"].replace("passwd.pdf", "")
    from app.db.session import db_session
    from app.models import Document
    with db_session() as db:
        key = db.get(Document, uuid.UUID(res["document_id"])).storage_key
    assert key == f"{o['firm_id']}/{c['id']}/{hashlib.sha256(b'%PDF-1.4 traversal').hexdigest()}"


def test_batch_limit_and_pdf_limit(api, world, sent, monkeypatch):
    from app.core.config import get_settings
    s = get_settings()
    o = world.signup("Lim Owner", firm="Lim Firm")
    c = world.client(o, "Lim Client")
    monkeypatch.setattr(s, "max_files_per_batch", 2)
    r = world.upload(o, c["id"], b"%PDF-1.4 1", b"%PDF-1.4 2", b"%PDF-1.4 3", names=["1.pdf", "2.pdf", "3.pdf"])
    assert r.status_code == 422 and r.json()["results"][0]["code"] == "batch_too_large"
    monkeypatch.setattr(s, "max_files_per_batch", 20)
    monkeypatch.setattr(s, "max_pdfs_per_client", 2)
    res = world.upload(o, c["id"], b"%PDF-1.4 a", b"%PDF-1.4 b", b"%PDF-1.4 c", names=["a.pdf", "b.pdf", "c.pdf"]).json()["results"]
    assert [x["result"] for x in res] == ["accepted", "accepted", "rejected"] and res[2]["code"] == "pdf_limit"
    # images have their own allowance
    assert world.upload(o, c["id"], _png(), names=["p.png"]).json()["results"][0]["result"] == "accepted"


def test_identical_bytes_same_workspace_create_no_duplicate(api, world, sent):
    o = world.signup("Dup Owner", firm="Dup Firm2")
    c = world.client(o, "Dup Client")
    first = world.upload(o, c["id"], b"%PDF-1.4 same-bytes", names=["one.pdf"]).json()["results"][0]
    again = world.upload(o, c["id"], b"%PDF-1.4 same-bytes", names=["renamed-copy.pdf"]).json()["results"][0]
    assert again["result"] == "duplicate" and again["duplicate_of"] == first["document_id"] and again["job_id"] is None
    assert "No new record" in again["message"]
    docs = api.get(f"/api/clients/{c['id']}/documents", headers=o["h"]).json()
    assert docs["total"] == 1
    assert len([m for m in sent if m[0].endswith("extract_document")]) == 1  # no second job queued


def test_same_filename_different_bytes_is_a_new_document(api, world, sent):
    o = world.signup("Name Owner", firm="Name Firm")
    c = world.client(o, "Name Client")
    a = world.upload(o, c["id"], b"%PDF-1.4 version-1", names=["invoice.pdf"]).json()["results"][0]
    b = world.upload(o, c["id"], b"%PDF-1.4 version-2", names=["invoice.pdf"]).json()["results"][0]
    assert a["result"] == b["result"] == "accepted" and a["document_id"] != b["document_id"]
    assert api.get(f"/api/clients/{c['id']}/documents", headers=o["h"]).json()["total"] == 2


def test_same_bytes_in_different_workspaces_are_independent(api, world, sent):
    o = world.signup("Ws Owner", firm="Ws Firm")
    c1, c2 = world.client(o, "WS One"), world.client(o, "WS Two")
    r1 = world.upload(o, c1["id"], b"%PDF-1.4 shared", names=["s.pdf"]).json()["results"][0]
    r2 = world.upload(o, c2["id"], b"%PDF-1.4 shared", names=["s.pdf"]).json()["results"][0]
    assert r1["result"] == r2["result"] == "accepted" and r1["document_id"] != r2["document_id"]


def test_database_enforces_uniqueness_even_if_app_check_is_bypassed(api, world, sent):
    from sqlalchemy.exc import IntegrityError
    from app.db.session import db_session
    from app.models import Document
    o = world.signup("Uniq Owner", firm="Uniq Firm")
    c = world.client(o, "Uniq Client")
    r = world.upload(o, c["id"], b"%PDF-1.4 uniq", names=["u.pdf"]).json()["results"][0]
    with db_session() as db:
        d = db.get(Document, uuid.UUID(r["document_id"]))
        clone = Document(firm_id=d.firm_id, client_id=d.client_id, original_filename="other-name.pdf",
                         content_type=d.content_type, size_bytes=d.size_bytes, sha256=d.sha256, storage_key=d.storage_key,
                         uploaded_by=d.uploaded_by)
        db.add(clone)
        with pytest.raises(IntegrityError):
            db.flush()


def test_enqueue_failure_does_not_lose_the_upload(api, world, monkeypatch):
    """If Redis is down at upload time the document is still stored and stays QUEUED for the sweeper."""
    from app.workers import dispatch

    def boom(*a, **k):
        raise ConnectionError("redis down")
    monkeypatch.setattr(dispatch, "send", boom)
    o = world.signup("Redis Owner", firm="Redis Firm")
    c = world.client(o, "Redis Client")
    r = world.upload(o, c["id"], b"%PDF-1.4 resilient", names=["r.pdf"])
    assert r.status_code == 202 and r.json()["results"][0]["result"] == "accepted"
    d = api.get(f"/api/documents/{r.json()['results'][0]['document_id']}", headers=o["h"]).json()
    assert d["status"] == "QUEUED"


def test_original_file_download_requires_access_and_returns_exact_bytes(api, world, sent):
    o = world.signup("Dl Owner", firm="Dl Firm")
    other = world.signup("Dl Other", firm="Dl Other Firm")
    c = world.client(o, "Dl Client")
    data = b"%PDF-1.4 download-me"
    r = world.upload(o, c["id"], data, names=["d.pdf"]).json()["results"][0]
    got = api.get(f"/api/documents/{r['document_id']}/file", headers=o["h"])
    assert got.status_code == 200 and got.content == data and got.headers["x-content-type-options"] == "nosniff"
    assert api.get(f"/api/documents/{r['document_id']}/file", headers=other["h"]).status_code == 404
    assert api.get(f"/api/documents/{r['document_id']}/file").status_code == 401
