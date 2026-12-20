"""Documents API: upload, list, get, delete. Full ingestion pipeline."""
import hashlib
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.database.models import Document, DocumentChunk
from app.ingestion.pipeline import validate_file, extract_pages, chunk_pages, content_hash, new_id
from app.services.embeddings import embed_texts
from app.schemas.schemas import DocumentOut
from app.core.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/upload", response_model=DocumentOut)
async def upload(file: UploadFile = File(...), db: Session = Depends(get_db)):
    data = await file.read()
    try:
        ext = validate_file(file.filename or "upload", len(data))
    except ValueError as e:
        raise HTTPException(400, str(e))
    digest = content_hash(data)
    existing = db.query(Document).filter(Document.content_hash == digest).first()
    if existing:
        return DocumentOut(id=existing.id, filename=existing.filename, file_type=existing.file_type,
                           status=existing.status, chunk_count=existing.chunk_count, error="Duplicate skipped")
    doc_id = new_id()
    doc = Document(id=doc_id, filename=file.filename or "upload", file_type=ext.lstrip("."),
                   file_size=len(data), status="indexing", content_hash=digest)
    db.add(doc)
    db.commit()
    try:
        pages = extract_pages(file.filename or "upload", data)
        chunks = chunk_pages(pages)
        if not chunks:
            raise ValueError("No extractable text found in file")
        embeddings = embed_texts([c["text"] for c in chunks])
        for i, (c, emb) in enumerate(zip(chunks, embeddings)):
            db.add(DocumentChunk(document_id=doc_id, chunk_index=i, page_number=c["page_number"],
                                 text=c["text"], embedding=emb,
                                 metadata_json={"filename": doc.filename}))
        doc.chunk_count = len(chunks)
        doc.status = "indexed"
        db.commit()
    except Exception as e:
        logger.exception("Ingestion failed")
        doc.status = "failed"
        doc.error = str(e)[:500]
        db.commit()
        raise HTTPException(422, f"Ingestion failed: {e}")
    return DocumentOut(id=doc.id, filename=doc.filename, file_type=doc.file_type,
                       status=doc.status, chunk_count=doc.chunk_count)


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)):
    docs = db.query(Document).order_by(Document.created_at.desc()).all()
    return [DocumentOut(id=d.id, filename=d.filename, file_type=d.file_type, status=d.status,
                        chunk_count=d.chunk_count, error=d.error or "") for d in docs]


@router.get("/{document_id}")
def get_document(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(404, "Document not found")
    chunks = db.query(DocumentChunk).filter(DocumentChunk.document_id == document_id).order_by(DocumentChunk.chunk_index).all()
    return {"id": doc.id, "filename": doc.filename, "file_type": doc.file_type, "status": doc.status,
            "chunk_count": doc.chunk_count, "error": doc.error,
            "chunks": [{"chunk_index": c.chunk_index, "page_number": c.page_number, "text": c.text[:500]} for c in chunks]}


@router.delete("/{document_id}")
def delete_document(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(404, "Document not found")
    db.delete(doc)
    db.commit()
    return {"deleted": document_id}
