"""Single choke point for tenant authorization.

Rules (see LLD/authentication-and-authorization.md):
  * firm owner/admin  -> manager of every client workspace in that firm
  * client membership -> access to exactly that workspace (role accountant | client_user)
  * firm accountant without assignment -> NO access to the workspace
A client in another firm is reported as 404 (no existence leak). A client in the caller's own
firm that they are not assigned to is 403.
Authorization is evaluated on every request and never cached.
"""
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Forbidden, NotFound
from app.models import ClientMembership, ClientWorkspace, FirmMembership, User

MANAGER_ROLES = ("owner", "admin")


@dataclass
class ClientAccess:
    client: ClientWorkspace
    role: str  # manager | accountant | client_user

    @property
    def can_manage(self) -> bool:
        return self.role == "manager"


class AccessService:
    def __init__(self, db: Session, user: User):
        self.db = db
        self.user = user

    # ---- firm level ---------------------------------------------------------
    def firm_membership(self, firm_id: uuid.UUID) -> FirmMembership | None:
        return self.db.scalar(
            select(FirmMembership).where(FirmMembership.firm_id == firm_id, FirmMembership.user_id == self.user.id)
        )

    def require_firm(self, firm_id: uuid.UUID, *, manage: bool = False) -> FirmMembership:
        m = self.firm_membership(firm_id)
        if m is None:
            raise NotFound("Firm not found")
        if manage and m.role not in MANAGER_ROLES:
            raise Forbidden("Only firm owners and admins can do this")
        return m

    # ---- client level -------------------------------------------------------
    def client_access(self, client_id: uuid.UUID, *, manage: bool = False) -> ClientAccess:
        client = self.db.get(ClientWorkspace, client_id)
        if client is None:
            raise NotFound("Client workspace not found")
        fm = self.firm_membership(client.firm_id)
        if fm is not None and fm.role in MANAGER_ROLES:
            access = ClientAccess(client, "manager")
        else:
            cm = self.db.scalar(
                select(ClientMembership).where(
                    ClientMembership.client_id == client_id, ClientMembership.user_id == self.user.id
                )
            )
            if cm is None:
                if fm is not None:
                    raise Forbidden("You are not assigned to this client workspace")
                raise NotFound("Client workspace not found")
            access = ClientAccess(client, cm.role)
        if manage and not access.can_manage:
            raise Forbidden("Only firm owners and admins can manage this workspace")
        return access

    def accessible_clients(self, firm_id: uuid.UUID | None = None) -> list[tuple[ClientWorkspace, str]]:
        managed_firms = select(FirmMembership.firm_id).where(
            FirmMembership.user_id == self.user.id, FirmMembership.role.in_(MANAGER_ROLES)
        )
        out: dict[uuid.UUID, tuple[ClientWorkspace, str]] = {}
        q = select(ClientWorkspace).where(ClientWorkspace.firm_id.in_(managed_firms))
        for c in self.db.scalars(q):
            out[c.id] = (c, "manager")
        q2 = (
            select(ClientWorkspace, ClientMembership.role)
            .join(ClientMembership, ClientMembership.client_id == ClientWorkspace.id)
            .where(ClientMembership.user_id == self.user.id)
        )
        for c, role in self.db.execute(q2):
            out.setdefault(c.id, (c, role))
        items = [v for v in out.values() if firm_id is None or v[0].firm_id == firm_id]
        return sorted(items, key=lambda t: t[0].name.lower())
