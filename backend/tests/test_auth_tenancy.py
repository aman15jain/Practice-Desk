"""T-AUTH / T-TEN / T-ISO: authentication, roles and tenant isolation, enforced on the server."""
import uuid

import pytest


def test_register_login_me_and_password_is_hashed(api, world):
    u = world.signup("Asha Rao", firm="Rao & Co")
    assert u["me"]["firms"][0]["role"] == "owner"
    r = api.post("/api/auth/login", json={"email": u["email"], "password": "CorrectHorse#99"})
    assert r.status_code == 200 and r.json()["token_type"] == "bearer"
    from app.db.session import db_session
    from app.models import User
    from sqlalchemy import select
    with db_session() as db:
        h = db.scalar(select(User.password_hash).where(User.email == u["email"]))
    assert h.startswith("$argon2") and "CorrectHorse" not in h


def test_bad_login_and_missing_or_forged_token(api, world):
    u = world.signup("Bad Login", firm="BL Firm")
    assert api.post("/api/auth/login", json={"email": u["email"], "password": "wrong-password"}).status_code == 401
    assert api.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x" * 12}).status_code == 401
    assert api.get("/api/auth/me").status_code == 401
    assert api.get("/api/auth/me", headers={"Authorization": "Bearer not.a.jwt"}).status_code == 401


def test_expired_token_rejected(api, world):
    import jwt as pyjwt
    from datetime import datetime, timedelta, timezone
    from app.core.config import get_settings
    u = world.signup("Exp User", firm="Exp Firm")
    s = get_settings()
    tok = pyjwt.encode({"sub": u["id"], "exp": datetime.now(timezone.utc) - timedelta(minutes=1)}, s.jwt_secret, algorithm=s.jwt_algorithm)
    assert api.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_duplicate_email_and_weak_password(api, world):
    u = world.signup("Dup One", firm="Dup Firm")
    r = api.post("/api/auth/register", json={"email": u["email"], "password": "CorrectHorse#99", "full_name": "x"})
    assert r.status_code == 409
    assert api.post("/api/auth/register", json={"email": "short@example.com", "password": "short", "full_name": "x"}).status_code == 422


def test_signup_never_grants_access_to_existing_firm(api, world):
    """A new user with the same firm NAME is a different tenant, and sees nothing of the existing one."""
    a = world.signup("Owner A", firm="Acme Accounting")
    c = world.client(a, "Acme Client")
    b = world.signup("Stranger B", firm="Acme Accounting")
    assert b["firm_id"] != a["firm_id"]
    assert api.get(f"/api/clients/{c['id']}", headers=b["h"]).status_code == 404
    assert api.get(f"/api/firms/{a['firm_id']}", headers=b["h"]).status_code == 404
    assert api.get("/api/clients", headers=b["h"]).json() == []


def test_user_without_firm_has_no_access(api, world):
    a = world.signup("Owner C", firm="C Firm")
    c = world.client(a, "C Client")
    lone = world.signup("No Firm User")
    assert lone["me"]["firms"] == []
    assert api.get(f"/api/clients/{c['id']}", headers=lone["h"]).status_code == 404


def test_invitation_flow_and_email_binding(api, world):
    owner = world.signup("Inv Owner", firm="Inv Firm")
    inv = api.post(f"/api/firms/{owner['firm_id']}/invitations", headers=owner["h"],
                   json={"email": "new.acct@example.com", "role": "accountant"}).json()
    # wrong email cannot use the token
    r = api.post("/api/auth/register", json={"email": "attacker@example.com", "password": "CorrectHorse#99",
                                             "full_name": "Attacker", "invite_token": inv["token"]})
    assert r.status_code == 403
    ok = world.signup("New Acct", invite=inv["token"], email="new.acct@example.com")
    assert ok["me"]["firms"][0]["role"] == "accountant"
    # token is single-use
    r2 = api.post("/api/auth/register", json={"email": "new.acct@example.org", "password": "CorrectHorse#99",
                                              "full_name": "Again", "invite_token": inv["token"]})
    assert r2.status_code in (403, 422)


def test_only_managers_create_clients_and_assign(api, world):
    owner = world.signup("Mgr Owner", firm="Mgr Firm")
    inv = api.post(f"/api/firms/{owner['firm_id']}/invitations", headers=owner["h"],
                   json={"email": f"acct.{uuid.uuid4().hex[:5]}@example.com", "role": "accountant"}).json()
    acct = world.signup("Plain Accountant", invite=inv["token"], email=inv["email"])
    r = api.post("/api/clients", headers=acct["h"], json={"firm_id": owner["firm_id"], "name": "Sneaky"})
    assert r.status_code == 403
    c = world.client(owner, "Managed Client")
    r = api.post(f"/api/clients/{c['id']}/members", headers=acct["h"], json={"email": acct["email"], "role": "accountant"})
    assert r.status_code in (403,)


def _firm_with_two_clients_and_accountants(api, world):
    owner = world.signup("Two Owner", firm="Two Firm")
    ca = world.client(owner, "Juniper Transit")
    cb = world.client(owner, "Meridian Venue Works")
    users = {}
    for nm in ("alice", "bob"):
        inv = api.post(f"/api/firms/{owner['firm_id']}/invitations", headers=owner["h"],
                       json={"email": f"{nm}.{uuid.uuid4().hex[:5]}@example.com", "role": "accountant"}).json()
        users[nm] = world.signup(nm.title(), invite=inv["token"], email=inv["email"])
    api.post(f"/api/clients/{ca['id']}/members", headers=owner["h"], json={"email": users["alice"]["email"], "role": "accountant"})
    api.post(f"/api/clients/{cb['id']}/members", headers=owner["h"], json={"email": users["bob"]["email"], "role": "accountant"})
    return owner, ca, cb, users


def test_accountant_sees_only_assigned_clients_unassigned_is_denied(api, world):
    owner, ca, cb, u = _firm_with_two_clients_and_accountants(api, world)
    alice = u["alice"]
    names = [c["name"] for c in api.get("/api/clients", headers=alice["h"]).json()]
    assert names == ["Juniper Transit"]
    assert api.get(f"/api/clients/{ca['id']}", headers=alice["h"]).status_code == 200
    # same firm, not assigned -> 403
    assert api.get(f"/api/clients/{cb['id']}", headers=alice["h"]).status_code == 403
    assert api.get(f"/api/clients/{cb['id']}/documents", headers=alice["h"]).status_code == 403
    assert api.get(f"/api/clients/{cb['id']}/stats", headers=alice["h"]).status_code == 403
    assert api.post("/api/chat/sessions", headers=alice["h"], json={"client_id": cb["id"]}).status_code == 403
    assert api.post("/api/search", headers=alice["h"], json={"client_id": cb["id"], "query": "steel supplier"}).status_code == 403
    assert api.get(f"/api/exports/clients/{cb['id']}", headers=alice["h"]).status_code == 403
    # managers see both
    assert len(api.get("/api/clients", headers=owner["h"]).json()) == 2


def test_dashboard_counts_only_accessible_clients(api, world, sent):
    owner, ca, cb, u = _firm_with_two_clients_and_accountants(api, world)
    world.upload(owner, cb["id"], b"%PDF-1.4 only meridian", names=["m.pdf"])
    assert api.get("/api/dashboard", headers=u["alice"]["h"]).json()["documents"] == 0
    assert api.get("/api/dashboard", headers=u["bob"]["h"]).json()["documents"] == 1


def test_cross_firm_access_is_denied_everywhere(api, world, sent):
    a = world.signup("Firm A Owner", firm="Firm A")
    b = world.signup("Firm B Owner", firm="Firm B")
    ca = world.client(a, "A Client")
    up = world.upload(a, ca["id"], b"%PDF-1.4 secret-a", names=["a.pdf"]).json()["results"][0]
    doc_id, job_id = up["document_id"], up["job_id"]
    H = b["h"]
    for method, url, kw in [
        ("get", f"/api/clients/{ca['id']}", {}),
        ("patch", f"/api/clients/{ca['id']}", {"json": {"name": "hijack"}}),
        ("get", f"/api/clients/{ca['id']}/documents", {}),
        ("get", f"/api/clients/{ca['id']}/members", {}),
        ("get", f"/api/clients/{ca['id']}/stats", {}),
        ("get", f"/api/clients/{ca['id']}/jobs", {}),
        ("get", f"/api/documents/{doc_id}", {}),
        ("get", f"/api/documents/{doc_id}/file", {}),
        ("get", f"/api/documents/{doc_id}/extraction", {}),
        ("post", f"/api/documents/{doc_id}/retry", {}),
        ("get", f"/api/jobs/{job_id}", {}),
        ("get", f"/api/exports/documents/{doc_id}", {}),
        ("get", f"/api/exports/clients/{ca['id']}", {}),
        ("get", f"/api/firms/{a['firm_id']}", {}),
        ("get", f"/api/firms/{a['firm_id']}/members", {}),
        ("post", f"/api/firms/{a['firm_id']}/invitations", {"json": {"email": "x@example.com", "role": "accountant"}}),
        ("post", "/api/chat/sessions", {"json": {"client_id": ca["id"]}}),
        ("post", "/api/chat/ask", {"json": {"client_id": ca["id"], "question": "anything at all"}}),
        ("post", "/api/search", {"json": {"client_id": ca["id"], "query": "anything at all"}}),
        ("get", f"/api/chat/sessions?client_id={ca['id']}", {}),
    ]:
        r = getattr(api, method)(url, headers=H, **kw)
        assert r.status_code in (403, 404), f"{method.upper()} {url} -> {r.status_code}"
    r = api.post(f"/api/clients/{ca['id']}/documents/upload", headers=H, files=[("files", ("x.pdf", b"%PDF-1.4 x", "application/pdf"))])
    assert r.status_code in (403, 404)
    # creating a client in someone else's firm
    assert api.post("/api/clients", headers=H, json={"firm_id": a["firm_id"], "name": "Injected"}).status_code in (403, 404)
    # and the owner still has everything
    assert api.get(f"/api/documents/{doc_id}", headers=a["h"]).status_code == 200


def test_client_user_confined_to_own_workspace(api, world):
    owner = world.signup("CU Owner", firm="CU Firm")
    mine = world.client(owner, "Cedar Fulfilment")
    other = world.client(owner, "Other Client")
    r = api.post(f"/api/clients/{mine['id']}/members", headers=owner["h"], json={"email": "cu@example.com", "role": "client_user"})
    assert r.status_code == 201 and "token" in r.json()  # unknown email -> invitation
    cu = world.signup("Client User", invite=r.json()["token"], email="cu@example.com")
    assert [c["name"] for c in api.get("/api/clients", headers=cu["h"]).json()] == ["Cedar Fulfilment"]
    # a client user has no firm membership at all, so other workspaces of the firm do not even "exist" to them
    assert api.get(f"/api/clients/{other['id']}", headers=cu["h"]).status_code == 404
    assert api.get(f"/api/clients/{other['id']}/documents", headers=cu["h"]).status_code == 404
    assert api.get(f"/api/clients/{mine['id']}", headers=cu["h"]).status_code == 200
    # can upload and chat in own workspace, cannot manage
    assert api.post(f"/api/clients/{mine['id']}/documents/upload", headers=cu["h"],
                    files=[("files", ("c.pdf", b"%PDF-1.4 client doc", "application/pdf"))]).status_code == 202
    assert api.patch(f"/api/clients/{mine['id']}", headers=cu["h"], json={"name": "renamed"}).status_code == 403
    assert api.get(f"/api/clients/{mine['id']}/members", headers=cu["h"]).status_code == 403
    assert api.get(f"/api/firms/{owner['firm_id']}/members", headers=cu["h"]).status_code == 404  # not a firm member


def test_assigning_accountant_requires_firm_membership(api, world):
    owner = world.signup("Assign Owner", firm="Assign Firm")
    outsider = world.signup("Outsider", firm="Other Firm")
    c = world.client(owner, "Assign Client")
    r = api.post(f"/api/clients/{c['id']}/members", headers=owner["h"], json={"email": outsider["email"], "role": "accountant"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "not_a_firm_member"
    assert api.get(f"/api/clients/{c['id']}", headers=outsider["h"]).status_code == 404


def test_member_role_management(api, world):
    owner = world.signup("RM Owner", firm="RM Firm")
    inv = api.post(f"/api/firms/{owner['firm_id']}/invitations", headers=owner["h"],
                   json={"email": f"rm.{uuid.uuid4().hex[:5]}@example.com", "role": "accountant"}).json()
    acct = world.signup("RM Acct", invite=inv["token"], email=inv["email"])
    members = api.get(f"/api/firms/{owner['firm_id']}/members", headers=owner["h"]).json()
    mid = next(m["id"] for m in members if m["email"] == acct["email"])
    owner_mid = next(m["id"] for m in members if m["role"] == "owner")
    assert api.patch(f"/api/members/{mid}", headers=acct["h"], json={"role": "admin"}).status_code == 403
    assert api.patch(f"/api/members/{owner_mid}", headers=owner["h"], json={"role": "admin"}).status_code == 403
    assert api.patch(f"/api/members/{mid}", headers=owner["h"], json={"role": "admin"}).json()["role"] == "admin"
    assert api.delete(f"/api/members/{owner_mid}", headers=owner["h"]).status_code == 403


def test_composite_fk_blocks_cross_tenant_rows_at_db_level(api, world):
    """Defence in depth: even a buggy query cannot attach a document to a client under the wrong firm."""
    from sqlalchemy.exc import IntegrityError
    from app.db.session import db_session
    from app.models import Document
    a = world.signup("FK Owner A", firm="FK A")
    b = world.signup("FK Owner B", firm="FK B")
    ca = world.client(a, "FK Client")
    with db_session() as db:
        d = Document(firm_id=uuid.UUID(b["firm_id"]), client_id=uuid.UUID(ca["id"]), original_filename="x.pdf",
                     content_type="application/pdf", size_bytes=1, sha256="0" * 64, storage_key="k",
                     uploaded_by=uuid.UUID(a["id"]))
        db.add(d)
        with pytest.raises(IntegrityError):
            db.flush()



def test_production_refuses_unsafe_defaults():
    import pytest

    from app.core.config import Settings
    from app.main import _check_production_settings

    _check_production_settings(Settings(env="development"))  # dev is permissive
    with pytest.raises(RuntimeError) as e:
        _check_production_settings(Settings(env="production", jwt_secret="change-me-in-env", enable_fault_injection=True))
    msg = str(e.value)
    assert "JWT_SECRET" in msg and "ENABLE_FAULT_INJECTION" in msg
    _check_production_settings(Settings(env="production", jwt_secret="x" * 40, storage_backend="s3", enable_fault_injection=False))


def test_database_url_normalisation_and_ssl_defaults():
    from app.core.config import Settings
    assert Settings(database_url="postgres://u:p@h.example.com:5432/d").database_url == "postgresql+psycopg://u:p@h.example.com:5432/d?sslmode=require"
    assert Settings(database_url="postgresql://u:p@h.example.com/d?sslmode=verify-full").database_url == "postgresql+psycopg://u:p@h.example.com/d?sslmode=verify-full"
    local = "postgresql+psycopg://u:p@db:5432/d"
    assert Settings(database_url=local).database_url == local                      # local compose DB stays plain
    assert not Settings(database_url=local).uses_transaction_pooler
    assert Settings(database_url="postgresql://u:p@pool.example.com:6543/postgres").uses_transaction_pooler
