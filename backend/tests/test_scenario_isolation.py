"""Scenario 5 (assignment): two independent firms, two client workspaces in one firm, separate sessions.
Real fixtures, real extraction/OCR/indexing/retrieval; direct backend API requests (not UI)."""
import pytest

from app.services.rag import llm as llm_mod
from tests.conftest import needs_tesseract

STEEL_Q = "Who supplied our steel, who manufactured it, and what is the GSTIN?"


@pytest.fixture(scope="module")
def tenants(api):
    import uuid
    from app.workers import dispatch
    from tests.conftest import Worker, World
    box = []
    orig = dispatch.send
    dispatch.send = lambda task, args, queue, countdown=None: box.append((task, list(args), queue))
    w, wk = World(api), Worker(box)
    a = w.signup("Aster Owner", firm="Aster & Co")
    b = w.signup("Birch Owner", firm="Birch Partners")
    jun, mer = w.client(a, "Juniper Transit"), w.client(a, "Meridian Venue Works")
    ced = w.client(b, "Cedar Fulfilment")
    inv = lambda n: api.post(f"/api/firms/{a['firm_id']}/invitations", headers=a["h"], json={"email": f"{n}.{uuid.uuid4().hex[:5]}@example.com", "role": "accountant"}).json()
    alice_i, bob_i = inv("alice"), inv("bob")
    alice = w.signup("Alice", invite=alice_i["token"], email=alice_i["email"])
    bob = w.signup("Bob", invite=bob_i["token"], email=bob_i["email"])
    api.post(f"/api/clients/{jun['id']}/members", headers=a["h"], json={"email": alice["email"], "role": "accountant"})
    api.post(f"/api/clients/{mer['id']}/members", headers=a["h"], json={"email": bob["email"], "role": "accountant"})
    docs = {
        "jun_steel": w.upload_fixture(a, jun["id"], "01_Juniper_Transit/01_steel_tax_invoice.pdf")["document_id"],
        "mer_steel": w.upload_fixture(a, mer["id"], "02_Meridian_Venue_Works/01_steel_distributor_invoice.pdf")["document_id"],
        "mer_reg": w.upload_fixture(a, mer["id"], "02_Meridian_Venue_Works/03_manufacturer_registration_scan.pdf")["document_id"],
    }
    wk.run()
    yield dict(w=w, a=a, b=b, alice=alice, bob=bob, jun=jun, mer=mer, ced=ced, docs=docs, box=box, worker=wk)
    dispatch.send = orig


def _search(api, who, cid, q=STEEL_Q, doc=None):
    body = {"client_id": cid, "query": q}
    if doc:
        body["document_id"] = doc
    return api.post("/api/search", headers=who["h"], json=body)


def test_all_fixture_documents_became_ready(api, tenants):
    for d in tenants["docs"].values():
        assert api.get(f"/api/documents/{d}", headers=tenants["a"]["h"]).json()["status"] == "READY"


def test_same_steel_question_gives_different_evidence_per_workspace(api, tenants):
    j = _search(api, tenants["alice"], tenants["jun"]["id"]).json()
    m = _search(api, tenants["bob"], tenants["mer"]["id"]).json()
    jtxt = " ".join(r["quote"] for r in j["results"])
    mtxt = " ".join(r["quote"] for r in m["results"])
    assert "Northforge Steelworks" in jtxt and "Rivetlane" not in jtxt and "Arcbeam" not in jtxt
    assert "Rivetlane Metals Distribution" in mtxt and "Arcbeam Rolling Works" in mtxt and "Northforge" not in mtxt
    assert {r["document_id"] for r in j["results"]} <= {tenants["docs"]["jun_steel"]}
    assert {r["document_id"] for r in m["results"]} <= {tenants["docs"]["mer_steel"], tenants["docs"]["mer_reg"]}
    # party roles are stated separately in the Meridian summary evidence
    summary = next(r for r in m["results"] if "Seller / supplier" in r["quote"])
    assert "Manufacturer as stated on this document: Arcbeam Rolling Works" in summary["quote"]
    assert "Bill-to party (buyer / customer): Meridian Venue Works" in summary["quote"]


def test_answer_prompt_separates_roles_and_never_mixes_clients(api, tenants, monkeypatch):
    class Spy:
        name = "spy"
        prompts = []
        def generate(self, system, prompt):
            self.prompts.append((system, prompt))
            return llm_mod.LLMAnswer.model_validate({"found": True, "answer": "ok", "claims": [{"text": "x", "evidence": ["E1"]}], "conflicts": []})
    spy = Spy()
    monkeypatch.setattr(llm_mod, "get_llm", lambda: spy)
    api.post("/api/chat/ask", headers=tenants["alice"]["h"], json={"client_id": tenants["jun"]["id"], "question": STEEL_Q})
    api.post("/api/chat/ask", headers=tenants["bob"]["h"], json={"client_id": tenants["mer"]["id"], "question": STEEL_Q})
    (sys_j, p_j), (sys_m, p_m) = spy.prompts
    assert "Northforge" in p_j and "Rivetlane" not in p_j and "Arcbeam" not in p_j      # the LLM never sees another client's text
    assert "Rivetlane" in p_m and "Northforge" not in p_m
    for s in (sys_j, sys_m):
        assert "BILL-TO" in s and "MANUFACTURER" in s and "GST REGISTRANT" in s and "NOT the manufacturer" in s


def test_unassigned_member_of_same_firm_is_denied_on_every_surface(api, tenants):
    alice, mer, doc = tenants["alice"], tenants["mer"], tenants["docs"]["mer_steel"]   # Alice is assigned to Juniper only
    for method, url, kw in [("get", f"/api/clients/{mer['id']}", {}), ("get", f"/api/clients/{mer['id']}/documents", {}),
                            ("get", f"/api/documents/{doc}", {}), ("get", f"/api/documents/{doc}/file", {}),
                            ("get", f"/api/documents/{doc}/extraction", {}), ("get", f"/api/exports/documents/{doc}", {}),
                            ("post", "/api/search", {"json": {"client_id": mer["id"], "query": STEEL_Q}}),
                            ("post", "/api/chat/ask", {"json": {"client_id": mer["id"], "question": STEEL_Q}}),
                            ("post", f"/api/documents/{doc}/retry", {})]:
        r = getattr(api, method)(url, headers=alice["h"], **kw)
        assert r.status_code == 403, f"{method} {url} -> {r.status_code}"


def test_member_of_another_firm_is_denied_on_every_surface(api, tenants):
    b, jun, doc = tenants["b"], tenants["jun"], tenants["docs"]["jun_steel"]
    for method, url, kw in [("get", f"/api/clients/{jun['id']}", {}), ("get", f"/api/documents/{doc}", {}),
                            ("get", f"/api/documents/{doc}/file", {}), ("get", f"/api/documents/{doc}/extraction", {}),
                            ("post", "/api/search", {"json": {"client_id": jun["id"], "query": STEEL_Q}}),
                            ("post", "/api/chat/ask", {"json": {"client_id": jun["id"], "question": STEEL_Q}}),
                            ("get", f"/api/exports/clients/{jun['id']}", {})]:
        assert getattr(api, method)(url, headers=b["h"], **kw).status_code == 404, f"{method} {url}"


def test_citation_documents_cannot_be_opened_across_tenants(api, tenants, monkeypatch):
    monkeypatch.setattr(llm_mod, "get_llm", lambda: type("L", (), {"name": "x", "generate": lambda s, sy, p: llm_mod.LLMAnswer.model_validate(
        {"found": True, "answer": "a", "claims": [{"text": "t", "evidence": ["E1"]}], "conflicts": []})})())
    r = api.post("/api/chat/ask", headers=tenants["alice"]["h"], json={"client_id": tenants["jun"]["id"], "question": STEEL_Q}).json()
    cit = r["citations"][0]
    assert api.get(f"/api/documents/{cit['document_id']}/file", headers=tenants["alice"]["h"]).status_code == 200
    assert api.get(f"/api/documents/{cit['document_id']}/file", headers=tenants["bob"]["h"]).status_code == 403   # same firm, not assigned
    assert api.get(f"/api/documents/{cit['document_id']}/file", headers=tenants["b"]["h"]).status_code == 404     # other firm


def test_firm_a_queries_ready_documents_while_firm_b_upload_is_processing(api, tenants):
    """Firm B's upload sits QUEUED/PROCESSING; Firm A keeps working and never sees it."""
    w, b, ced = tenants["w"], tenants["b"], tenants["ced"]
    up = w.upload_fixture(b, ced["id"], "03_Cedar_Fulfilment/02_vendor_agreement_24_pages.pdf")
    assert api.get(f"/api/documents/{up['document_id']}", headers=b["h"]).json()["status"] == "QUEUED"   # B is mid-flight
    r = _search(api, tenants["alice"], tenants["jun"]["id"])
    assert r.status_code == 200 and r.json()["results"] and all(x["document_id"] == tenants["docs"]["jun_steel"] for x in r.json()["results"])
    assert _search(api, tenants["b"], ced["id"], "claim deadline delayed shipment").json()["results"] == []   # B's own doc not searchable yet
    tenants["worker"].run()
    done = _search(api, tenants["b"], ced["id"], "claim deadline delayed temperature-controlled shipment").json()
    assert done["results"] and done["results"][0]["page"] == 13
    assert _search(api, tenants["alice"], tenants["jun"]["id"], "claim deadline delayed temperature-controlled shipment").json()["results"] == []  # Firm A never sees B's agreement


def test_switching_clients_does_not_carry_chat_context(api, tenants, monkeypatch):
    monkeypatch.setattr(llm_mod, "get_llm", lambda: None)
    o = tenants["a"]
    first = api.post("/api/chat/ask", headers=o["h"], json={"client_id": tenants["jun"]["id"], "question": STEEL_Q}).json()
    # the UI would start a fresh session for the new client; replaying the old session id there is refused
    assert api.post("/api/chat/ask", headers=o["h"], json={"client_id": tenants["mer"]["id"], "question": STEEL_Q, "session_id": first["session_id"]}).status_code == 404
    fresh = api.post("/api/chat/ask", headers=o["h"], json={"client_id": tenants["mer"]["id"], "question": STEEL_Q}).json()
    assert fresh["session_id"] != first["session_id"]
    assert all(c["document_id"] != tenants["docs"]["jun_steel"] for c in fresh["citations"])


@needs_tesseract
def test_manufacturer_gstin_comes_only_from_the_manufacturer_registration(api, tenants):
    """The distributor's GSTIN must not be presented as the manufacturer's; the registration scan is a separate citation."""
    m = _search(api, tenants["bob"], tenants["mer"]["id"], "What GSTIN belongs to the manufacturer Arcbeam Rolling Works registration?").json()
    reg = [r for r in m["results"] if r["document_id"] == tenants["docs"]["mer_reg"]]
    assert reg, [(r["document_name"], r["page"]) for r in m["results"]]
    assert "05DEMOX0071R1ZX" not in reg[0]["quote"]  # that is Rivetlane's (distributor) GSTIN
