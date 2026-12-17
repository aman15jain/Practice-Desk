import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import access_service
from app.api.documents import load_document
from app.db.session import get_db
from app.models import Document
from app.services.access import AccessService
from app.services.extraction.view import build_extraction_view

router = APIRouter(prefix="/api/exports", tags=["exports"])


@router.get("/documents/{document_id}")
def export_document(document_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    doc = load_document(db, acc, document_id)
    body = build_extraction_view(db, doc).model_dump_json(indent=2)
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="extraction-{doc.id}.json"'})


@router.get("/clients/{client_id}")
def export_client(client_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    """All extractions for one authorised workspace."""
    acc.client_access(client_id)
    docs = db.scalars(select(Document).where(Document.client_id == client_id).order_by(Document.created_at)).all()
    import json
    payload = [json.loads(build_extraction_view(db, d).model_dump_json()) for d in docs]
    return Response(json.dumps({"client_id": str(client_id), "documents": payload}, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="client-{client_id}-extractions.json"'})
