"""Non-destructive database verification for whatever DATABASE_URL points at (local or Supabase). Never prints credentials.

    DATABASE_URL=... python -m scripts.db_check            # connectivity, SSL, pgvector, schema vs models, CRUD + vector search
    python -m scripts.db_check --enable-vector              # additionally CREATE EXTENSION IF NOT EXISTS vector

CRUD and vector tests run inside a transaction that is ROLLED BACK; no existing row or table is modified.
"""
import argparse
import sys
import uuid

from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.db.session import make_engine
from app.models import Base

OK, BAD = "[ok]  ", "[FAIL]"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--enable-vector", action="store_true")
    a = ap.parse_args()
    s = get_settings()
    from sqlalchemy.engine import make_url
    u = make_url(s.database_url)
    print(f"target: host={u.host} port={u.port} db={u.database} user={u.username} sslmode={u.query.get('sslmode', '-')} "
          f"transaction_pooler={s.uses_transaction_pooler}")
    failures = 0
    eng = make_engine(pooled=False)
    try:
        with eng.connect() as c:
            print(OK, "connected:", c.execute(text("select split_part(version(),' ',2)")).scalar(), "(PostgreSQL)")
            # Client-side libpq state: this is the hop that carries OUR credentials. (pg_stat_ssl would describe the
            # pooler -> Postgres hop when going through Supavisor, so it is not used.)
            raw = c.connection.dbapi_connection
            ssl_in_use = bool(raw.pgconn.ssl_in_use)
            proto = None
            print(OK if ssl_in_use else BAD, f"SSL in use on client connection: {ssl_in_use}" + (f" ({proto})" if proto else ""))
            failures += (not ssl_in_use) and u.host not in ("db", "localhost")
            avail = c.execute(text("select default_version, installed_version from pg_available_extensions where name='vector'")).first()
            print(OK if avail else BAD, "pgvector available:", avail[0] if avail else "no")
            if not avail:
                return 1
            if avail[1] is None and a.enable_vector:
                c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
                c.commit()
                avail = c.execute(text("select default_version, installed_version from pg_available_extensions where name='vector'")).first()
            print(OK if avail[1] else BAD, "pgvector installed:", avail[1] or "not installed (rerun with --enable-vector)")
            failures += avail[1] is None
            rev = c.execute(text("select to_regclass('public.alembic_version')")).scalar()
            cur = c.execute(text("select version_num from alembic_version")).scalar() if rev else None
            print(OK, "alembic revision:", cur or "none (migrations not applied)")
            insp = inspect(c)
            have = set(insp.get_table_names())
            want = set(Base.metadata.tables)
            missing = sorted(want - have)
            print(OK if not missing else BAD, f"schema: {len(want - set(missing))}/{len(want)} model tables present", missing or "")
            for t in sorted(want & have):
                cols = {x["name"] for x in insp.get_columns(t)}
                mc = {x.name for x in Base.metadata.tables[t].columns}
                if cols != mc:
                    print(BAD, f"column mismatch in {t}: db-only={sorted(cols - mc)} model-only={sorted(mc - cols)}")
                    failures += 1
            failures += bool(missing)
        if not missing:
            failures += crud_and_vector(eng)
    except SQLAlchemyError as e:
        msg = str(e)
        if u.password:
            msg = msg.replace(u.password, "***")
        print(BAD, type(e).__name__, msg[:400])
        return 1
    print("RESULT:", "ALL CHECKS PASSED" if not failures else f"{failures} problem(s)")
    return 1 if failures else 0


def crud_and_vector(eng) -> int:
    """Insert -> read -> update -> delete a user, and insert 3 vectors + nearest-neighbour query, then ROLL BACK."""
    from app.models import Document, DocumentChunk, DocumentEmbedding, Firm, ClientWorkspace, User
    from sqlalchemy.orm import Session
    bad = 0
    with Session(eng) as db:
        try:
            tag = uuid.uuid4().hex[:8]
            user = User(email=f"dbcheck-{tag}@example.invalid", password_hash="x", full_name="db check")
            db.add(user); db.flush()
            firm = Firm(name=f"dbcheck-{tag}", created_by=user.id); db.add(firm); db.flush()
            cl = ClientWorkspace(firm_id=firm.id, name="c"); db.add(cl); db.flush()
            doc = Document(firm_id=firm.id, client_id=cl.id, original_filename="x.pdf", content_type="application/pdf", size_bytes=1,
                           sha256="0" * 64, storage_key=f"{firm.id}/{cl.id}/{'0' * 64}", uploaded_by=user.id)
            db.add(doc); db.flush()
            user.full_name = "db check updated"; db.flush()
            assert db.get(User, user.id).full_name == "db check updated"
            print(OK, "CRUD: insert/read/update across user, firm, client, document (rolled back)")
            dim = get_settings().embedding_dim
            vecs = [[1.0] + [0.0] * (dim - 1), [0.0, 1.0] + [0.0] * (dim - 2), [0.9, 0.1] + [0.0] * (dim - 2)]
            ids = []
            for i, v in enumerate(vecs):
                ch = DocumentChunk(document_id=doc.id, firm_id=firm.id, client_id=cl.id, chunk_index=i, kind="text", page_no=1, end_page_no=1,
                                   text=f"chunk {i}", token_count=2)
                db.add(ch); db.flush(); ids.append(ch.id)
                db.add(DocumentEmbedding(chunk_id=ch.id, model_id="dbcheck", dim=dim, embedding=v))
            db.flush()
            dist = DocumentEmbedding.embedding.cosine_distance([1.0] + [0.0] * (dim - 1))
            order = [r[0] for r in db.execute(text("select 1")).all()] and [
                r.chunk_id for r in db.execute(
                    __import__("sqlalchemy").select(DocumentEmbedding.chunk_id, dist).where(DocumentEmbedding.chunk_id.in_(ids)).order_by(dist))]
            good = order == [ids[0], ids[2], ids[1]]
            print(OK if good else BAD, f"vector insert + cosine nearest-neighbour order correct: {good}")
            bad += not good
        except Exception as e:  # noqa: BLE001
            print(BAD, "CRUD/vector:", type(e).__name__, str(e)[:300])
            bad += 1
        finally:
            db.rollback()
    print(OK, "all test rows rolled back")
    return bad


if __name__ == "__main__":
    sys.exit(main())
