import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import access_service, current_user
from app.core.errors import Forbidden, NotFound
from app.db.session import get_db
from app.models import Firm, FirmMembership, User
from app.schemas.api import FirmCreate, FirmOut, InviteIn, InviteOut, MemberOut, MemberRoleUpdate
from app.services import accounts
from app.services.access import AccessService

router = APIRouter(prefix="/api", tags=["firms"])


@router.post("/firms", response_model=FirmOut, status_code=status.HTTP_201_CREATED)
def create_firm(body: FirmCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    firm = accounts.create_firm(db, user, body.name)
    db.commit()
    return firm


@router.get("/firms/{firm_id}", response_model=FirmOut)
def get_firm(firm_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    acc.require_firm(firm_id)
    return db.get(Firm, firm_id)


@router.get("/firms/{firm_id}/members", response_model=list[MemberOut])
def list_members(firm_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    acc.require_firm(firm_id)
    rows = db.execute(
        select(FirmMembership, User).join(User, User.id == FirmMembership.user_id)
        .where(FirmMembership.firm_id == firm_id).order_by(User.full_name)
    ).all()
    return [MemberOut(id=m.id, user_id=u.id, email=u.email, full_name=u.full_name, role=m.role) for m, u in rows]


@router.post("/firms/{firm_id}/invitations", response_model=InviteOut, status_code=status.HTTP_201_CREATED)
def invite(firm_id: uuid.UUID, body: InviteIn, user: User = Depends(current_user),
           acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    me = acc.require_firm(firm_id, manage=True)
    if body.role == "admin" and me.role != "owner":
        raise Forbidden("Only the owner can invite admins")
    inv, raw = accounts.create_invitation(db, firm_id=firm_id, inviter=user, email=body.email,
                                          role=body.role, client_id=body.client_id)
    db.commit()
    return InviteOut(id=inv.id, email=inv.email, role=inv.role, client_id=inv.client_id,
                     expires_at=inv.expires_at, token=raw)


def _member(db: Session, acc: AccessService, member_id: uuid.UUID) -> FirmMembership:
    m = db.get(FirmMembership, member_id)
    if m is None:
        raise NotFound("Member not found")
    acc.require_firm(m.firm_id, manage=True)  # 404 for foreign firms, 403 for non-managers
    return m


@router.patch("/members/{member_id}", response_model=MemberOut)
def update_member(member_id: uuid.UUID, body: MemberRoleUpdate, acc: AccessService = Depends(access_service),
                  db: Session = Depends(get_db)):
    m = _member(db, acc, member_id)
    if m.role == "owner":
        raise Forbidden("The owner's role cannot be changed")
    if body.role == "admin" and acc.require_firm(m.firm_id).role != "owner":
        raise Forbidden("Only the owner can promote admins")
    m.role = body.role
    db.commit()
    u = db.get(User, m.user_id)
    return MemberOut(id=m.id, user_id=u.id, email=u.email, full_name=u.full_name, role=m.role)


@router.delete("/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(member_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    m = _member(db, acc, member_id)
    if m.role == "owner":
        raise Forbidden("The owner cannot be removed")
    # drop their client assignments within this firm too
    from sqlalchemy import delete
    from app.models import ClientMembership
    db.execute(delete(ClientMembership).where(ClientMembership.firm_id == m.firm_id, ClientMembership.user_id == m.user_id))
    db.delete(m)
    db.commit()
    return Response(status_code=204)
