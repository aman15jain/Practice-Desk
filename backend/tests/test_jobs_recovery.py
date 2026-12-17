"""T-JOB / T-REC: state transitions, failure isolation, bounded retry, idempotency, recovery."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import redis
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.session import db_session
from app.models import (Document, DocumentChunk, DocumentEmbedding, DocumentPage, ExtractedField, InvoiceLineItem,
                        ProcessingJob)
from tests.conftest import fixture_path
from tests.helpers import make_invoice_pdf


def _doc(api, o, doc_id):
    return api.get(f"/api/documents/{doc_id}", headers=o["h"]).json()


def _setup(world, name):
    o = world.signup(name, firm=f"{name} Firm")
    return o, world.client(o, f"{name} Client")


def test_status_transitions_queued_to_ready_and_searchable_only_at_ready(api, world, worker, sent):
    o, c = _setup(world, "Trans")
    r = world.upload(o, c["id"], make_invoice_pdf(), names=["inv.pdf"]).json()["results"][0]
    assert _doc(api, o, r["document_id"])["status"] == "QUEUED"
    # run ONLY extraction -> still not READY, still not searchable
    task, args, queue = sent.pop(0)
    from app.services import jobs
    assert jobs.run_extraction_stage(uuid.UUID(args[0])).action == "done"
    d = _doc(api, o, r["document_id"])
    assert d["extraction_status"] == "READY" and d["indexing_status"] == "QUEUED" and d["status"] == "PROCESSING"
    s = api.post("/api/search", headers=o["h"], json={"client_id": c["id"], "query": "Widget A"}).json()
    assert s["results"] == []  # extraction done but NOT indexed -> not searchable
    worker.run()
    d = _doc(api, o, r["document_id"])
    assert d["status"] == "READY" and d["ready_at"]
    s = api.post("/api/search", headers=o["h"], json={"client_id": c["id"], "query": "Widget A"}).json()
    assert s["results"] and s["results"][0]["document_id"] == r["document_id"]


def test_job_records_attempts_and_stages(api, world, worker):
    o, c = _setup(world, "Jobrec")
    r = world.upload(o, c["id"], make_invoice_pdf(), names=["i.pdf"]).json()["results"][0]
    worker.run()
    jobs = api.get(f"/api/clients/{c['id']}/jobs", headers=o["h"]).json()
    stages = {j["stage"]: j for j in jobs}
    assert stages["extraction"]["status"] == "READY" and stages["extraction"]["attempt"] == 1
    assert stages["indexing"]["status"] == "READY"
    assert api.get(f"/api/jobs/{r['job_id']}", headers=o["h"]).json()["stage"] == "extraction"


def test_damaged_pdf_fails_clearly_at_extraction_and_does_not_block_others(api, world, worker):
    o, c = _setup(world, "Damaged")
    bad = world.upload_fixture(o, c["id"], "04_OCR_And_Recovery/corrupted_invoice_expected_failure.pdf")
    good = world.upload(o, c["id"], make_invoice_pdf(), names=["good.pdf"]).json()["results"][0]
    worker.run()
    b = _doc(api, o, bad["document_id"])
    assert b["status"] == "FAILED" and b["error_stage"] == "extraction" and b["error_code"] == "corrupt_pdf"
    assert b["indexing_status"] == "QUEUED"  # never reached indexing; failure is attributable to extraction
    assert "damaged" in b["error_message"].lower()
    g = _doc(api, o, good["document_id"])
    assert g["status"] == "READY"
    # permanent failures are not retried automatically
    job = api.get(f"/api/jobs/{bad['job_id']}", headers=o["h"]).json()
    assert job["status"] == "FAILED" and job["attempt"] == 1
    # and a failed doc is never searchable
    s = api.post("/api/search", headers=o["h"], json={"client_id": c["id"], "query": "invoice"}).json()
    assert all(x["document_id"] != bad["document_id"] for x in s["results"])


def test_transient_failure_then_safe_retry_without_duplicate_output(api, world, worker):
    o, c = _setup(world, "Transient")
    r = world.upload(o, c["id"], make_invoice_pdf(), names=["t.pdf"]).json()["results"][0]
    doc_id = r["document_id"]
    inj = api.post("/api/jobs/debug/fault", headers=o["h"], json={"document_id": doc_id, "stage": "extraction", "failures": 2})
    assert inj.status_code == 202
    worker.run()
    d = _doc(api, o, doc_id)
    assert d["status"] == "READY"
    job = next(j for j in api.get(f"/api/clients/{c['id']}/jobs", headers=o["h"]).json() if j["stage"] == "extraction")
    assert job["attempt"] == 3 and job["status"] == "READY"  # 2 injected failures + 1 success, within max 3
    assert [o_[2] for o_ in worker.outcomes if o_[0] == "extract_document"] == ["retry", "retry", "done"]
    with db_session() as db:
        did = uuid.UUID(doc_id)
        assert db.scalar(select(func.count()).select_from(DocumentPage).where(DocumentPage.document_id == did)) == 1
        n_items = db.scalar(select(func.count()).select_from(InvoiceLineItem).where(InvoiceLineItem.document_id == did))
        assert n_items == 2  # not 6: no duplicates after retries


def test_retries_are_bounded_then_fail_with_clear_message_and_explicit_retry_recovers(api, world, worker):
    o, c = _setup(world, "Bounded")
    r = world.upload(o, c["id"], make_invoice_pdf(), names=["b.pdf"]).json()["results"][0]
    doc_id = r["document_id"]
    api.post("/api/jobs/debug/fault", headers=o["h"], json={"document_id": doc_id, "stage": "extraction", "failures": 5})
    worker.run()
    d = _doc(api, o, doc_id)
    assert d["status"] == "FAILED" and d["error_stage"] == "extraction" and d["error_code"] == "retries_exhausted"
    assert "3 attempts" in d["error_message"]
    assert len([x for x in worker.outcomes if x[0] == "extract_document"]) == 3  # no infinite loop
    # user-triggered retry: clear remaining faults, then the same document recovers
    redis.Redis.from_url(get_settings().redis_url).delete(f"pd:fault:{doc_id}:extraction")
    rr = api.post(f"/api/documents/{doc_id}/retry", headers=o["h"])
    assert rr.status_code == 202
    worker.run()
    assert _doc(api, o, doc_id)["status"] == "READY"
    # retrying something that is not failed is refused
    assert api.post(f"/api/documents/{doc_id}/retry", headers=o["h"]).status_code == 409


def test_indexing_failure_is_distinguishable_from_extraction_failure(api, world, worker):
    o, c = _setup(world, "Idxfail")
    r = world.upload(o, c["id"], make_invoice_pdf(), names=["x.pdf"]).json()["results"][0]
    api.post("/api/jobs/debug/fault", headers=o["h"], json={"document_id": r["document_id"], "stage": "indexing", "failures": 5})
    worker.run()
    d = _doc(api, o, r["document_id"])
    assert d["status"] == "FAILED" and d["error_stage"] == "indexing"
    assert d["extraction_status"] == "READY" and d["indexing_status"] == "FAILED"
    # extracted data stays inspectable although the document is not searchable
    assert api.get(f"/api/documents/{r['document_id']}/extraction", headers=o["h"]).json()["line_items"]
    assert api.post("/api/search", headers=o["h"], json={"client_id": c["id"], "query": "Widget"}).json()["results"] == []


def test_reprocessing_is_idempotent_no_duplicate_chunks_or_vectors(api, world, worker):
    o, c = _setup(world, "Idem")
    r = world.upload(o, c["id"], make_invoice_pdf(), names=["i.pdf"]).json()["results"][0]
    worker.run()
    did = uuid.UUID(r["document_id"])
    from app.services import jobs
    from app.services.extraction.persist import persist_extraction
    from app.services.extraction import pipeline
    from app.services.retrieval.indexer import index_document_content
    from app.storage.backends import get_storage

    def counts():
        with db_session() as db:
            return tuple(db.scalar(select(func.count()).select_from(m).where(col == did)) for m, col in
                         ((DocumentPage, DocumentPage.document_id), (ExtractedField, ExtractedField.document_id),
                          (InvoiceLineItem, InvoiceLineItem.document_id), (DocumentChunk, DocumentChunk.document_id)))
    before = counts()
    with db_session() as db:  # simulate "some work was already written" then the whole thing re-runs
        doc = db.get(Document, did)
        data = get_storage().get(doc.storage_key)
        for _ in range(2):
            persist_extraction(db, doc, pipeline.extract(data, doc.content_type, pipeline.analyze(data, doc.content_type)))
            index_document_content(db, doc)
            db.commit()
    assert counts() == before
    with db_session() as db:
        n_chunks = db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.document_id == did, DocumentChunk.kind != "section"))
        n_emb = db.scalar(select(func.count()).select_from(DocumentEmbedding).join(DocumentChunk, DocumentChunk.id == DocumentEmbedding.chunk_id).where(DocumentChunk.document_id == did))
        assert n_chunks == n_emb  # every retrievable chunk has exactly one vector


def test_duplicate_delivery_of_same_message_is_a_noop(api, world, worker, sent):
    o, c = _setup(world, "Dupmsg")
    r = world.upload(o, c["id"], make_invoice_pdf(), names=["d.pdf"]).json()["results"][0]
    msg = sent[0]
    worker.run()
    sent.append(msg)  # broker redelivers the original extraction message after success
    outs = worker.run()
    assert outs[-1][2] == "skipped"
    assert _doc(api, o, r["document_id"])["status"] == "READY"
    with db_session() as db:
        assert db.scalar(select(func.count()).select_from(InvoiceLineItem).where(InvoiceLineItem.document_id == uuid.UUID(r["document_id"]))) == 2


def test_sweeper_recovers_job_whose_worker_died(api, world, worker, sent):
    from app.services import jobs
    o, c = _setup(world, "Sweep")
    r = world.upload(o, c["id"], make_invoice_pdf(), names=["s.pdf"]).json()["results"][0]
    did = uuid.UUID(r["document_id"])
    sent.clear()
    with db_session() as db:  # simulate: worker claimed the job then died (lease in the past)
        d, j = db.get(Document, did), db.scalar(select(ProcessingJob).where(ProcessingJob.document_id == did))
        d.extraction_status, j.status, j.attempt = "PROCESSING", "PROCESSING", 1
        j.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()
    assert jobs.sweep_stale_jobs()["recovered"] == 1
    assert [m[0].rsplit(".", 1)[1] for m in sent] == ["extract_document"]
    worker.run()
    assert _doc(api, o, r["document_id"])["status"] == "READY"


def test_sweeper_fails_job_that_keeps_losing_workers(api, world, sent):
    from app.services import jobs
    o, c = _setup(world, "Sweepfail")
    r = world.upload(o, c["id"], make_invoice_pdf(), names=["s.pdf"]).json()["results"][0]
    did = uuid.UUID(r["document_id"])
    with db_session() as db:
        d, j = db.get(Document, did), db.scalar(select(ProcessingJob).where(ProcessingJob.document_id == did))
        d.extraction_status, j.status, j.attempt = "PROCESSING", "PROCESSING", j.max_attempts
        j.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()
    assert jobs.sweep_stale_jobs()["failed"] == 1
    d = _doc(api, o, r["document_id"])
    assert d["status"] == "FAILED" and d["error_code"] == "worker_lost"


def test_lost_queue_message_is_recovered_by_sweeper(api, world, worker, sent):
    from app.services import jobs
    o, c = _setup(world, "Lostmsg")
    r = world.upload(o, c["id"], make_invoice_pdf(), names=["l.pdf"]).json()["results"][0]
    sent.clear()  # Redis lost the message
    with db_session() as db:
        db.get(Document, uuid.UUID(r["document_id"])).updated_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        db.commit()
    assert jobs.sweep_stale_jobs()["requeued"] >= 1
    worker.run()
    assert _doc(api, o, r["document_id"])["status"] == "READY"


def test_firm_ocr_slots_bound_concurrency_and_isolate_firms(api, world):
    """One busy firm cannot take another firm's OCR slots (fairness)."""
    from app.services import jobs
    f1, f2 = uuid.uuid4(), uuid.uuid4()
    n = get_settings().ocr_slots_per_firm
    held = [jobs.acquire_ocr_slot(f1, f"t{i}") for i in range(n)]
    assert all(held) and jobs.acquire_ocr_slot(f1, "overflow") is None  # firm 1 saturated
    assert jobs.acquire_ocr_slot(f2, "other") is not None             # firm 2 unaffected
    jobs.release_ocr_slot(held[0], "t0")
    assert jobs.acquire_ocr_slot(f1, "after-release") is not None


def test_documents_indexed_earlier_stay_searchable_while_a_new_upload_processes(api, world, worker, sent):
    o, c = _setup(world, "Concurrent")
    first = world.upload(o, c["id"], make_invoice_pdf(vendor="Alpha Metals", number="AM-1"), names=["first.pdf"]).json()["results"][0]
    worker.run()
    second = world.upload(o, c["id"], make_invoice_pdf(vendor="Beta Timber", number="BT-2", rows=(("Oak plank", "4", "10.00", "40.00"),),
                                                       subtotal="40.00", tax="7.20", total="47.20"), names=["second.pdf"]).json()["results"][0]
    # second is queued (not processed): querying must still work against the first and exclude the second
    q = api.post("/api/search", headers=o["h"], json={"client_id": c["id"], "query": "Who is the seller on the invoice?"}).json()
    assert q["results"] and all(x["document_id"] == first["document_id"] for x in q["results"])
    assert _doc(api, o, second["document_id"])["status"] == "QUEUED"
    worker.run()  # now it becomes searchable
    q2 = api.post("/api/search", headers=o["h"], json={"client_id": c["id"], "query": "Oak plank"}).json()
    assert q2["results"][0]["document_id"] == second["document_id"]
