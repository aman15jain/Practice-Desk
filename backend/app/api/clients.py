import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import access_service, current_user
from app.core.errors import AppError, Conflict, NotFound
from app.db.session import get_db
from app.models import ClientMembership, ClientWorkspace, Document, Firm, FirmMembership, User
from app.repositories.documents import count_by_status
from app.schemas.api import (ActivityItem, ClientCreate, ClientMemberIn, ClientMemberOut, ClientOut,
                             ClientUpdate, InviteOut, StatsOut)
from app.services import accounts
from app.services.access import AccessService

router = APIRouter(prefix="/api", tags=["clients"])


def _out(db: Session, items: list[tuple[ClientWorkspace, str]]) -> list[ClientOut]:
    counts = count_by_status(db, [c.id for c, _ in items])
    firm_ids = {c.firm_id for c, _ in items}
    names = {f.id: f.name for f in db.scalars(select(Firm).where(Firm.id.in_(firm_ids)))} if firm_ids else {}
    out = []
    for c, role in items:
        k = counts[c.id]
        out.append(ClientOut(id=c.id, firm_id=c.firm_id, firm_name=names.get(c.firm_id, ""), name=c.name,
                             contact_email=c.contact_email, notes=c.notes, role=role, index_version=c.index_version,
                             doc_total=k["total"], doc_ready=k["READY"], doc_processing=k["PROCESSING"],
                             doc_failed=k["FAILED"]))
    return out


@router.get("/clients", response_model=list[ClientOut])
def list_clients(firm_id: uuid.UUID | None = None, acc: AccessService = Depends(access_service),
                 db: Session = Depends(get_db)):
    return _out(db, acc.accessible_clients(firm_id))


@router.post("/clients", response_model=ClientOut, status_code=status.HTTP_201_CREATED)
def create_client(body: ClientCreate, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    acc.require_firm(body.firm_id, manage=True)
    c = ClientWorkspace(firm_id=body.firm_id, name=body.name.strip(), contact_email=body.contact_email, notes=body.notes)
    db.add(c)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise Conflict("A client with this name already exists in the firm", code="client_exists")
    return _out(db, [(c, "manager")])[0]


@router.get("/clients/{client_id}", response_model=ClientOut)
def get_client(client_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    a = acc.client_access(client_id)
    return _out(db, [(a.client, a.role)])[0]


@router.patch("/clients/{client_id}", response_model=ClientOut)
def update_client(client_id: uuid.UUID, body: ClientUpdate, acc: AccessService = Depends(access_service),
                  db: Session = Depends(get_db)):
    a = acc.client_access(client_id, manage=True)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(a.client, k, v.strip() if isinstance(v, str) else v)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise Conflict("A client with this name already exists in the firm", code="client_exists")
    return _out(db, [(a.client, a.role)])[0]


@router.get("/clients/{client_id}/members", response_model=list[ClientMemberOut])
def list_client_members(client_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    acc.client_access(client_id, manage=True)
    rows = db.execute(select(ClientMembership, User).join(User, User.id == ClientMembership.user_id)
                      .where(ClientMembership.client_id == client_id).order_by(User.full_name)).all()
    return [ClientMemberOut(id=m.id, user_id=u.id, email=u.email, full_name=u.full_name, role=m.role) for m, u in rows]


@router.post("/clients/{client_id}/members", response_model=ClientMemberOut | InviteOut,
             status_code=status.HTTP_201_CREATED)
def add_client_member(client_id: uuid.UUID, body: ClientMemberIn, user: User = Depends(current_user),
                      acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    """Assign an existing firm accountant, or add/invite a client user.
    Accountants must already be members of the client's firm (assignment never grants firm membership)."""
    a = acc.client_access(client_id, manage=True)
    target = db.scalar(select(User).where(User.email == body.email.lower()))
    if body.role == "accountant":
        if target is None or not db.scalar(select(FirmMembership).where(
                FirmMembership.firm_id == a.client.firm_id, FirmMembership.user_id == target.id)):
            raise AppError("Only existing members of this firm can be assigned as accountants. "
                           "Invite them to the firm first.", code="not_a_firm_member", status_code=422)
    if target is None:
        inv, raw = accounts.create_invitation(db, firm_id=a.client.firm_id, inviter=user, email=body.email,
                                              role="client_user", client_id=client_id)
        db.commit()
        return InviteOut(id=inv.id, email=inv.email, role=inv.role, client_id=client_id,
                         expires_at=inv.expires_at, token=raw)
    if db.scalar(select(ClientMembership).where(ClientMembership.client_id == client_id,
                                                ClientMembership.user_id == target.id)):
        raise Conflict("Already assigned to this client", code="already_assigned")
    m = ClientMembership(client_id=client_id, firm_id=a.client.firm_id, user_id=target.id, role=body.role)
    db.add(m)
    db.commit()
    return ClientMemberOut(id=m.id, user_id=target.id, email=target.email, full_name=target.full_name, role=m.role)


@router.delete("/clients/{client_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_client_member(client_id: uuid.UUID, member_id: uuid.UUID, acc: AccessService = Depends(access_service),
                         db: Session = Depends(get_db)):
    acc.client_access(client_id, manage=True)
    m = db.scalar(select(ClientMembership).where(ClientMembership.id == member_id, ClientMembership.client_id == client_id))
    if m is None:
        raise NotFound("Assignment not found")
    db.delete(m)
    db.commit()
    return Response(status_code=204)


def _activity(db: Session, items: list[tuple[ClientWorkspace, str]], limit: int = 15) -> list[ActivityItem]:
    ids = {c.id: c.name for c, _ in items}
    if not ids:
        return []
    docs = db.scalars(select(Document).where(Document.client_id.in_(list(ids)))
                      .order_by(Document.updated_at.desc()).limit(limit))
    out = []
    for d in docs:
        st = d.status
        verb = {"READY": "is ready and searchable", "FAILED": f"failed during {d.error_stage or 'processing'}",
                "PROCESSING": "is being processed", "QUEUED": "was queued"}[st]
        out.append(ActivityItem(at=d.updated_at, kind=f"document_{st.lower()}", document_id=d.id, client_id=d.client_id,
                                client_name=ids[d.client_id], message=f"{d.original_filename} {verb}"))
    return out


@router.get("/clients/{client_id}/stats", response_model=StatsOut)
def client_stats(client_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    a = acc.client_access(client_id)
    k = count_by_status(db, [client_id])[client_id]
    return StatsOut(clients=1, documents=k["total"], ready=k["READY"], processing=k["PROCESSING"],
                    failed=k["FAILED"], recent_activity=_activity(db, [(a.client, a.role)]))


@router.get("/dashboard", response_model=StatsOut)
def dashboard(firm_id: uuid.UUID | None = Query(default=None), acc: AccessService = Depends(access_service),
              db: Session = Depends(get_db)):
    """Aggregates over ONLY the clients this user may access (optionally within one firm)."""
    items = acc.accessible_clients(firm_id)
    counts = count_by_status(db, [c.id for c, _ in items])
    tot = {"total": 0, "READY": 0, "PROCESSING": 0, "FAILED": 0}
    for v in counts.values():
        for key in tot:
            tot[key] += v[key]
    return StatsOut(clients=len(items), documents=tot["total"], ready=tot["READY"], processing=tot["PROCESSING"],
                    failed=tot["FAILED"], recent_activity=_activity(db, items))
