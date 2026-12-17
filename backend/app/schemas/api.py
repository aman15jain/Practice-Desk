import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------- auth ----------------
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)
    firm_name: str | None = Field(default=None, max_length=200)  # creates a solo/new practice
    invite_token: str | None = None  # joins an existing firm ONLY via a valid invitation

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class LoginIn(BaseModel):
    email: EmailStr
    password: str

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserOut(ORM):
    id: uuid.UUID
    email: str
    full_name: str


class FirmOut(ORM):
    id: uuid.UUID
    name: str


class FirmWithRole(BaseModel):
    firm: FirmOut
    role: str


class ClientBrief(BaseModel):
    id: uuid.UUID
    firm_id: uuid.UUID
    firm_name: str
    name: str
    role: str  # manager | accountant | client_user


class MeOut(BaseModel):
    user: UserOut
    firms: list[FirmWithRole]
    clients: list[ClientBrief]


# ---------------- firms / members ----------------
class FirmCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str


class MemberRoleUpdate(BaseModel):
    role: Literal["admin", "accountant"]


class InviteIn(BaseModel):
    email: EmailStr
    role: Literal["admin", "accountant", "client_user"]
    client_id: uuid.UUID | None = None


class InviteOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    client_id: uuid.UUID | None
    expires_at: datetime
    token: str  # shown once; demo substitute for an emailed link


class AcceptInviteIn(BaseModel):
    token: str


# ---------------- clients ----------------
class ClientCreate(BaseModel):
    firm_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    contact_email: EmailStr | None = None
    notes: str | None = Field(default=None, max_length=2000)


class ClientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    contact_email: EmailStr | None = None
    notes: str | None = Field(default=None, max_length=2000)


class ClientOut(BaseModel):
    id: uuid.UUID
    firm_id: uuid.UUID
    firm_name: str
    name: str
    contact_email: str | None
    notes: str | None
    role: str
    index_version: int
    doc_total: int = 0
    doc_ready: int = 0
    doc_processing: int = 0
    doc_failed: int = 0


class ClientMemberIn(BaseModel):
    email: EmailStr
    role: Literal["accountant", "client_user"]


class ClientMemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str


class ActivityItem(BaseModel):
    at: datetime
    kind: str
    document_id: uuid.UUID | None = None
    client_id: uuid.UUID
    client_name: str
    message: str


class StatsOut(BaseModel):
    clients: int
    documents: int
    ready: int
    processing: int
    failed: int
    recent_activity: list[ActivityItem]


# ---------------- documents ----------------
class DocumentOut(BaseModel):
    id: uuid.UUID
    client_id: uuid.UUID
    original_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    page_count: int | None
    doc_type: str | None
    status: str
    extraction_status: str
    indexing_status: str
    error_stage: str | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    ready_at: datetime | None


class UploadItemResult(BaseModel):
    filename: str
    result: Literal["accepted", "duplicate", "rejected"]
    document_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    status: str | None = None
    duplicate_of: uuid.UUID | None = None
    message: str | None = None
    code: str | None = None


class UploadOut(BaseModel):
    results: list[UploadItemResult]


class JobOut(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    client_id: uuid.UUID
    stage: str
    status: str
    attempt: int
    max_attempts: int
    error_class: str | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


# ---------------- extraction contract ----------------
class Provenance(BaseModel):
    document_id: uuid.UUID
    page: int = Field(ge=1)
    bbox: list[float] | None = None  # [x0, y0, x1, y1] in page units of `page_size`
    source_text: str | None = None
    method: str  # native | ocr | derived
    confidence: float | None = None
    needs_review: bool = False


class FieldOut(BaseModel):
    name: str
    value: str | None
    value_type: str
    provenance: Provenance


class LineItemOut(BaseModel):
    row_index: int
    sku: str | None
    description: str | None
    quantity: Decimal | None
    unit: str | None
    unit_price: Decimal | None
    amount: Decimal | None
    extra: dict[str, Any]
    provenance: Provenance


class WarningOut(BaseModel):
    code: str
    severity: str
    message: str
    detail: dict[str, Any]
    provenance: Provenance | None


class PageOut(BaseModel):
    page: int
    method: str
    width: float | None
    height: float | None
    ocr_confidence: float | None
    needs_review: bool
    text: str
    lines: list[dict[str, Any]]
    tables: list[dict[str, Any]]


class ExtractionOut(BaseModel):
    document_id: uuid.UUID
    filename: str
    status: str
    doc_type: str | None
    page_count: int | None
    currency: str | None = None
    fields: list[FieldOut]
    line_items: list[LineItemOut]
    totals: dict[str, Any]
    warnings: list[WarningOut]
    pages: list[PageOut]


# ---------------- chat / search ----------------
class AskIn(BaseModel):
    client_id: uuid.UUID
    question: str = Field(min_length=2, max_length=2000)
    session_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None  # None = all READY documents in the workspace


class CitationOut(BaseModel):
    label: str
    document_id: uuid.UUID
    document_name: str
    page: int
    bbox: list[float] | None
    quote: str
    context: str | None
    section_path: str | None
    chunk_id: uuid.UUID | None = None


class EvidenceOut(CitationOut):
    score: float
    sources: list[str]  # which retrievers found it: vector, bm25


class AnswerOut(BaseModel):
    session_id: uuid.UUID
    message_id: uuid.UUID
    answer: str
    found: bool
    llm_status: Literal["ok", "unavailable", "skipped", "invalid_output"]
    llm_message: str | None = None
    citations: list[CitationOut]
    conflicts: list[str]
    limitations: str | None = None
    cache: Literal["HIT", "MISS"]
    retrieval_ms: float
    index_version: int


class ChatSessionOut(ORM):
    id: uuid.UUID
    client_id: uuid.UUID
    title: str
    document_id: uuid.UUID | None
    created_at: datetime


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    created_at: datetime
    citations: list[CitationOut]
    payload: dict[str, Any]


class SearchIn(BaseModel):
    client_id: uuid.UUID
    query: str = Field(min_length=2, max_length=2000)
    document_id: uuid.UUID | None = None


class SearchOut(BaseModel):
    query: str
    results: list[EvidenceOut]
    cache: Literal["HIT", "MISS"]
    retrieval_ms: float
    index_version: int
