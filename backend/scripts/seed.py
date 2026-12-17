"""Seed demo tenants. Idempotent. Usage (inside the api container):

    python -m scripts.seed              # firms, users, clients, assignments
    python -m scripts.seed --upload     # also upload the fixture files through the real upload path (queued to Celery)

Topology (Scenario 5):
  Firm A "Aster & Co"      owner_a, alice (assigned Juniper only), bob (assigned Meridian only)
      clients: Juniper Transit, Meridian Venue Works
  Firm B "Birch Partners"  owner_b, carol (assigned Cedar)
      clients: Cedar Fulfilment          (+ client user dave, confined to Cedar)
  Solo "Eve Solo Practice" eve (one-person practice, no clients)
All demo accounts share SEED_DEMO_PASSWORD (default DemoPass#2026): DEMO ONLY, change for any shared deployment."""
import argparse
from pathlib import Path

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import db_session
from app.models import ClientMembership, ClientWorkspace, Firm, FirmMembership, User
from app.core.security import hash_password
from app.services.upload import IncomingFile, process_upload

DOMAIN = "demo.example.com"
FIXTURES = {
    "Juniper Transit": ["01_Juniper_Transit/01_steel_tax_invoice.pdf", "01_Juniper_Transit/02_timber_handwritten_scan.pdf",
                        "01_Juniper_Transit/03_safety_footwear_invoice.pdf"],
    "Meridian Venue Works": ["02_Meridian_Venue_Works/01_steel_distributor_invoice.pdf",
                             "02_Meridian_Venue_Works/02_credit_note_with_original_reference.pdf",
                             "02_Meridian_Venue_Works/03_manufacturer_registration_scan.pdf",
                             "02_Meridian_Venue_Works/04_GST_sectionwise_invoice_register.pdf"],
    "Cedar Fulfilment": ["03_Cedar_Fulfilment/01_cold_chain_service_notice.pdf", "03_Cedar_Fulfilment/02_vendor_agreement_24_pages.pdf",
                         "03_Cedar_Fulfilment/03_mixed_packet_handwritten_receiving_log.pdf"],
}


def _user(db, key, name):
    email = f"{key}@{DOMAIN}"
    u = db.scalar(select(User).where(User.email == email))
    if not u:
        u = User(email=email, full_name=name, password_hash=hash_password(get_settings().seed_demo_password))
        db.add(u)
        db.flush()
    return u


def _firm(db, name, owner):
    f = db.scalar(select(Firm).where(Firm.name == name, Firm.created_by == owner.id))
    if not f:
        f = Firm(name=name, created_by=owner.id)
        db.add(f)
        db.flush()
        db.add(FirmMembership(firm_id=f.id, user_id=owner.id, role="owner"))
    return f


def _member(db, firm, user, role):
    if not db.scalar(select(FirmMembership).where(FirmMembership.firm_id == firm.id, FirmMembership.user_id == user.id)):
        db.add(FirmMembership(firm_id=firm.id, user_id=user.id, role=role))


def _client(db, firm, name):
    c = db.scalar(select(ClientWorkspace).where(ClientWorkspace.firm_id == firm.id, ClientWorkspace.name == name))
    if not c:
        c = ClientWorkspace(firm_id=firm.id, name=name)
        db.add(c)
        db.flush()
    return c


def _assign(db, client, user, role):
    if not db.scalar(select(ClientMembership).where(ClientMembership.client_id == client.id, ClientMembership.user_id == user.id)):
        db.add(ClientMembership(client_id=client.id, firm_id=client.firm_id, user_id=user.id, role=role))


def seed(upload: bool, fixtures_dir: Path):
    with db_session() as db:
        owner_a, alice, bob = _user(db, "owner.a", "Olivia Aster"), _user(db, "alice", "Alice Accountant"), _user(db, "bob", "Bob Accountant")
        owner_b, carol, dave = _user(db, "owner.b", "Omar Birch"), _user(db, "carol", "Carol Accountant"), _user(db, "dave", "Dave (Cedar client user)")
        eve = _user(db, "eve", "Eve Solo")
        fa, fb, fe = _firm(db, "Aster & Co", owner_a), _firm(db, "Birch Partners", owner_b), _firm(db, "Eve Solo Practice", eve)
        _member(db, fa, alice, "accountant"); _member(db, fa, bob, "accountant"); _member(db, fb, carol, "accountant")
        jun, mer, ced = _client(db, fa, "Juniper Transit"), _client(db, fa, "Meridian Venue Works"), _client(db, fb, "Cedar Fulfilment")
        _assign(db, jun, alice, "accountant"); _assign(db, mer, bob, "accountant")
        _assign(db, ced, carol, "accountant"); _assign(db, ced, dave, "client_user")
        db.commit()
        if upload:
            for cname, client, uploader in (("Juniper Transit", jun, owner_a), ("Meridian Venue Works", mer, owner_a), ("Cedar Fulfilment", ced, owner_b)):
                files = [IncomingFile(Path(p).name, (fixtures_dir / p).read_bytes()) for p in FIXTURES[cname]]
                for r in process_upload(db, client=client, user=uploader, files=files):
                    print(f"{cname}: {r.filename}: {r.result} {r.document_id or ''}")
    print("seeded. Logins (password = SEED_DEMO_PASSWORD):")
    for k in ("owner.a", "alice", "bob", "owner.b", "carol", "dave", "eve"):
        print(f"  {k}@{DOMAIN}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--upload", action="store_true")
    ap.add_argument("--fixtures", default="/fixtures")
    ap.add_argument("--reset", action="store_true", help="DEMO ONLY: wipe every table and the Redis cache first")
    a = ap.parse_args()
    if a.reset:
        from sqlalchemy import text

        from app.db.session import get_engine
        from app.services.retrieval.cache import _client as get_redis
        with get_engine().begin() as conn:
            names = [r[0] for r in conn.execute(text(
                "select tablename from pg_tables where schemaname='public' and tablename <> 'alembic_version'"))]
            conn.execute(text("TRUNCATE " + ", ".join(f'"{n}"' for n in names) + " RESTART IDENTITY CASCADE"))
        get_redis().flushdb()
        print(f"reset: truncated {len(names)} tables and flushed redis")
    seed(a.upload, Path(a.fixtures))
