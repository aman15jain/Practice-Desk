import uuid

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import User
from app.services.access import AccessService


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"


def current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized("Missing bearer token")
    user_id: uuid.UUID | None = decode_access_token(authorization.split(" ", 1)[1].strip())
    if user_id is None:
        raise Unauthorized("Invalid or expired token")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise Unauthorized("Account not available")
    return user


def access_service(user: User = Depends(current_user), db: Session = Depends(get_db)) -> AccessService:
    return AccessService(db, user)
