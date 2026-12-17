from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.chat import _check_document
from app.api.deps import access_service
from app.db.session import get_db
from app.schemas.api import EvidenceOut, SearchIn, SearchOut
from app.services.access import AccessService
from app.services.retrieval.hybrid import retrieve

router = APIRouter(prefix="/api/search", tags=["search"])


@router.post("", response_model=SearchOut)
def search(body: SearchIn, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    """Ranked evidence only (no LLM). Scoped to READY documents of the authorised client."""
    a = acc.client_access(body.client_id)
    _check_document(db, a.client.id, body.document_id)
    res, cache_status, ms, version = retrieve(db, a.client, body.query, body.document_id)
    results = [EvidenceOut(label=f"E{i}", document_id=e.document_id, document_name=e.document_name, page=e.page, bbox=e.bbox,
                           quote=e.quote, context=e.context, section_path=e.section_path, chunk_id=e.chunk_id,
                           score=e.score, sources=e.sources) for i, e in enumerate(res.evidence, 1)] if res.gate_passed else []
    return SearchOut(query=body.query, results=results, cache=cache_status, retrieval_ms=round(ms, 1), index_version=version)
