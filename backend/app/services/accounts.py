"""Registration, invitations, memberships. Signup NEVER attaches a user to an existing firm
except through a valid, unexpired, email-matching invitation token."""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.core.security import hash_password, hash_token, new_invite_token
from app.models import ClientMembership, ClientWorkspace, Firm, FirmMembership, Invitation, User


def create_firm(db: Session, user: User, name: str) -> Firm:
    firm = Firm(name=name.strip(), created_by=user.id)
    db.add(firm)
    db.flush()
    db.add(FirmMembership(firm_id=firm.id, user_id=user.id, role="owner"))
    return firm


def register_user(db: Session, *, email: str, password: str, full_name: str,
                  firm_name: str | None, invite_token: str | None) -> User:
    if db.scalar(select(User).where(User.email == email)):
        raise Conflict("An account with this email already exists", code="email_taken")
    user = User(email=email, password_hash=hash_password(password), full_name=full_name.strip())
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise Conflict("An account with this email already exists", code="email_taken")
    if invite_token:
        _accept(db, user, invite_token)
    elif firm_name:
        create_firm(db, user, firm_name)
    db.commit()
    return user


def create_invitation(db: Session, *, firm_id: uuid.UUID, inviter: User, email: str, role: str,
                      client_id: uuid.UUID | None) -> tuple[Invitation, str]:
    if role == "client_user" and client_id is None:
        raise AppError("client_user invitations require a client_id", code="invalid_invite")
    if role != "client_user" and client_id is not None:
        raise AppError("Firm-role invitations must not specify a client", code="invalid_invite")
    if client_id is not None:
        c = db.get(ClientWorkspace, client_id)
        if c is None or c.firm_id != firm_id:
            raise NotFound("Client workspace not found")
    raw, hashed = new_invite_token()
    inv = Invitation(firm_id=firm_id, client_id=client_id, email=email.lower(), role=role,
                     token_hash=hashed, invited_by=inviter.id,
                     expires_at=datetime.now(timezone.utc) + timedelta(days=7))
    db.add(inv)
    db.flush()
    return inv, raw


def _accept(db: Session, user: User, raw_token: str) -> Invitation:
    inv = db.scalar(select(Invitation).where(Invitation.token_hash == hash_token(raw_token)))
    now = datetime.now(timezone.utc)
    if inv is None or inv.accepted_at is not None or inv.expires_at < now:
        raise Forbidden("Invitation is invalid, expired or already used", code="invalid_invitation")
    if inv.email != user.email:
        raise Forbidden("This invitation was issued to a different email address", code="invitation_email_mismatch")
    if inv.client_id is not None:
        exists = db.scalar(select(ClientMembership).where(
            ClientMembership.client_id == inv.client_id, ClientMembership.user_id == user.id))
        if not exists:
            db.add(ClientMembership(client_id=inv.client_id, firm_id=inv.firm_id, user_id=user.id, role="client_user"))
    else:
        exists = db.scalar(select(FirmMembership).where(
            FirmMembership.firm_id == inv.firm_id, FirmMembership.user_id == user.id))
        if not exists:
            db.add(FirmMembership(firm_id=inv.firm_id, user_id=user.id, role=inv.role))
    inv.accepted_at = now
    return inv


def accept_invitation(db: Session, user: User, raw_token: str) -> Invitation:
    inv = _accept(db, user, raw_token)
    db.commit()
    return inv
