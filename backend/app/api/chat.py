import uuid

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import access_service, current_user
from app.core.errors import Conflict, NotFound
from app.db.session import get_db
from app.models import ChatMessage, ChatSession, Document, READY, User
from app.schemas.api import AnswerOut, AskIn, ChatMessageOut, ChatSessionOut, CitationOut
from app.services.access import AccessService
from app.services.rag.answer import answer_question, persist_exchange

router = APIRouter(prefix="/api/chat", tags=["chat"])


class SessionIn(BaseModel):
    client_id: uuid.UUID
    document_id: uuid.UUID | None = None


def _own_session(db: Session, user: User, client_id: uuid.UUID, session_id: uuid.UUID) -> ChatSession:
    """A session is only reachable together with ITS client and its owner. A session id from another
    client (e.g. the previously selected workspace) is 404 here, so context can never leak across clients."""
    s = db.scalar(select(ChatSession).where(ChatSession.id == session_id, ChatSession.client_id == client_id,
                                            ChatSession.user_id == user.id))
    if s is None:
        raise NotFound("Conversation not found")
    return s


def _check_document(db: Session, client_id: uuid.UUID, document_id: uuid.UUID | None) -> None:
    if document_id is None:
        return
    d = db.scalar(select(Document).where(Document.id == document_id, Document.client_id == client_id))
    if d is None:
        raise NotFound("Document not found in this workspace")
    if d.status != READY:
        raise Conflict(f"'{d.original_filename}' is not searchable yet (status: {d.status}).", code="document_not_ready")


@router.post("/sessions", response_model=ChatSessionOut, status_code=status.HTTP_201_CREATED)
def new_session(body: SessionIn, user: User = Depends(current_user), acc: AccessService = Depends(access_service),
                db: Session = Depends(get_db)):
    a = acc.client_access(body.client_id)
    _check_document(db, a.client.id, body.document_id)
    s = ChatSession(firm_id=a.client.firm_id, client_id=a.client.id, user_id=user.id, document_id=body.document_id)
    db.add(s)
    db.commit()
    return s


@router.get("/sessions", response_model=list[ChatSessionOut])
def list_sessions(client_id: uuid.UUID = Query(...), user: User = Depends(current_user),
                  acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    acc.client_access(client_id)
    return list(db.scalars(select(ChatSession).where(ChatSession.client_id == client_id, ChatSession.user_id == user.id)
                           .order_by(ChatSession.created_at.desc()).limit(100)))


@router.get("/sessions/{session_id}/messages", response_model=list[ChatMessageOut])
def session_messages(session_id: uuid.UUID, client_id: uuid.UUID = Query(...), user: User = Depends(current_user),
                     acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    acc.client_access(client_id)
    s = _own_session(db, user, client_id, session_id)
    names = {}
    out = []
    for m in db.scalars(select(ChatMessage).where(ChatMessage.session_id == s.id, ChatMessage.client_id == client_id)
                        .order_by(ChatMessage.created_at, ChatMessage.role.desc())):
        cits = []
        for c in m.citations:
            if c.document_id not in names:
                d = db.get(Document, c.document_id)
                names[c.document_id] = d.original_filename if d and d.client_id == client_id else "(unavailable)"
            cits.append(CitationOut(label=c.label, document_id=c.document_id, document_name=names[c.document_id],
                                    page=c.page_no, bbox=c.bbox, quote=c.quote, context=c.context,
                                    section_path=c.section_path, chunk_id=c.chunk_id))
        out.append(ChatMessageOut(id=m.id, role=m.role, content=m.content, created_at=m.created_at,
                                  citations=cits, payload=m.payload or {}))
    return out


@router.post("/ask", response_model=AnswerOut)
def ask(body: AskIn, user: User = Depends(current_user), acc: AccessService = Depends(access_service),
        db: Session = Depends(get_db)):
    a = acc.client_access(body.client_id)  # authorization first, always, never cached
    _check_document(db, a.client.id, body.document_id)
    if body.session_id:
        session = _own_session(db, user, a.client.id, body.session_id)
    else:
        session = ChatSession(firm_id=a.client.firm_id, client_id=a.client.id, user_id=user.id, document_id=body.document_id)
        db.add(session)
        db.flush()
    r = answer_question(db, a.client, body.question, body.document_id)
    msg = persist_exchange(db, session, a.client, body.question, r)
    return AnswerOut(session_id=session.id, message_id=msg.id, answer=r.answer, found=r.found, llm_status=r.llm_status,
                     llm_message=r.llm_message, citations=[CitationOut(**{k: v for k, v in c.items()}) for c in r.citations],
                     conflicts=r.conflicts, limitations=r.limitations, cache=r.cache, retrieval_ms=r.retrieval_ms,
                     index_version=r.index_version)
