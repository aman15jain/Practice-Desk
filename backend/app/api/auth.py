from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Unauthorized, access_service, current_user
from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.models import Firm, FirmMembership, User
from app.schemas.api import (AcceptInviteIn, ClientBrief, FirmOut, FirmWithRole, LoginIn, MeOut,
                             RegisterIn, TokenOut, UserOut)
from app.services import accounts
from app.services.access import AccessService

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Pre-computed hash so login timing does not reveal whether an email exists.
_DUMMY_HASH = hash_password("not-a-real-password")


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    user = accounts.register_user(db, email=body.email, password=body.password, full_name=body.full_name,
                                  firm_name=body.firm_name, invite_token=body.invite_token)
    token, ttl = create_access_token(user.id)
    return TokenOut(access_token=token, expires_in=ttl)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email))
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok or not user.is_active:
        raise Unauthorized("Incorrect email or password")
    token, ttl = create_access_token(user.id)
    return TokenOut(access_token=token, expires_in=ttl)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(_: User = Depends(current_user)):
    """Tokens are stateless and short-lived; the client discards its token. Documented limitation:
    no server-side revocation list in this prototype."""
    return Response(status_code=204)


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user), acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Firm, FirmMembership.role).join(FirmMembership, FirmMembership.firm_id == Firm.id)
        .where(FirmMembership.user_id == user.id).order_by(Firm.name)
    ).all()
    firm_names = {f.id: f.name for f, _ in rows}
    clients = []
    for c, role in acc.accessible_clients():
        if c.firm_id not in firm_names:
            firm_names[c.firm_id] = db.get(Firm, c.firm_id).name
        clients.append(ClientBrief(id=c.id, firm_id=c.firm_id, firm_name=firm_names[c.firm_id], name=c.name, role=role))
    return MeOut(user=UserOut.model_validate(user),
                 firms=[FirmWithRole(firm=FirmOut.model_validate(f), role=r) for f, r in rows],
                 clients=clients)


@router.post("/accept-invitation", status_code=status.HTTP_204_NO_CONTENT)
def accept_invitation(body: AcceptInviteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    accounts.accept_invitation(db, user, body.token)
    return Response(status_code=204)
