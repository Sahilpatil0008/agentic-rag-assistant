"""Documents and the datasets extracted from them."""
import asyncio

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.ratelimit import rate_limit
from app.database.models import Dataset, Document, DocumentChunk
from app.database.session import get_db
from app.ingestion import pipeline
from app.ingestion.extract import SUPPORTED
from app.schemas.schemas import ChunkOut, DocumentDetail, DocumentOut
from app.services import datasets
from app.services.llm import ollama

router = APIRouter(prefix="/api", tags=["documents"])


async def _ingest(filename: str, data: bytes, background: BackgroundTasks) -> DocumentOut:
    doc, is_new = await pipeline.register(filename, data)
    if is_new:
        background.add_task(pipeline.process, doc.id, data)
    return DocumentOut.model_validate(doc).model_copy(update={"duplicate": not is_new})


@router.post("/documents/upload", response_model=DocumentOut, status_code=202,
             dependencies=[Depends(rate_limit("upload", settings.rate_limit_upload))])
async def upload(background: BackgroundTasks, file: UploadFile = File(...)):
    """Accept a file and index it in the background. Poll the document for its status."""
    limit = settings.max_document_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"The file is larger than the {settings.max_document_mb} MB limit.")
    await ollama.ensure_ready()
    return await _ingest(file.filename or "upload", data, background)


@router.post("/documents/samples", response_model=list[DocumentOut], status_code=202)
async def load_samples(background: BackgroundTasks):
    """Index the bundled sample files through the normal ingestion pipeline."""
    await ollama.ensure_ready()
    files = sorted(p for p in settings.sample_dir.rglob("*") if p.suffix.lstrip(".").lower() in SUPPORTED)
    if not files:
        raise HTTPException(404, "No sample files found.")
    return [await _ingest(p.name, await asyncio.to_thread(p.read_bytes), background) for p in files]


@router.get("/documents", response_model=list[DocumentOut])
async def list_documents(db: AsyncSession = Depends(get_db)):
    return list(await db.scalars(select(Document).order_by(Document.created_at.desc(), Document.filename)))


@router.get("/documents/{document_id}", response_model=DocumentDetail)
async def get_document(document_id: str, db: AsyncSession = Depends(get_db)):
    doc = await db.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found.")
    chunks = await db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == document_id)
                              .order_by(DocumentChunk.chunk_index).limit(200))
    base = DocumentOut.model_validate(doc).model_dump()
    return DocumentDetail(**base, chunks=[ChunkOut.model_validate(c) for c in chunks])


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(document_id: str):
    """Delete a document with its passages and datasets. Past research keeps its quoted evidence."""
    if not await pipeline.delete(document_id):
        raise HTTPException(404, "Document not found.")


@router.get("/datasets")
async def list_datasets(db: AsyncSession = Depends(get_db)) -> list[dict]:
    rows = (await db.execute(select(Dataset, Document.filename).join(Document).order_by(Dataset.table_name))).all()
    return [{"table_name": d.table_name, "row_count": d.row_count, "columns": d.columns, "filename": f,
             "document_id": d.document_id} for d, f in rows]


@router.get("/datasets/{table_name}/preview")
async def preview_dataset(table_name: str, db: AsyncSession = Depends(get_db)) -> dict:
    if not await db.scalar(select(Dataset.id).where(Dataset.table_name == table_name)):
        raise HTTPException(404, "Dataset not found.")
    return await asyncio.to_thread(datasets.preview, table_name)
