"""Ingestion: validate, extract, clean, chunk, embed, store, and register tables as SQL datasets."""
import asyncio
import hashlib
from pathlib import PurePath

from sqlalchemy import select

from app.core.errors import AppError
from app.core.logging import get_logger
from app.database.models import LOCAL_USER_ID, Dataset, Document, DocumentChunk
from app.database.session import SessionLocal
from app.ingestion.chunk import chunk_pages
from app.ingestion.extract import extract, validate_upload
from app.services import datasets
from app.services.llm import ollama

logger = get_logger(__name__)
_ingest_lock = asyncio.Semaphore(1)


async def register(filename: str, data: bytes) -> tuple[Document, bool]:
    """Validate and record an upload. Returns (document, is_new); identical content is never indexed twice."""
    filename = PurePath(filename.replace("\\", "/")).name[:500] or "upload"
    file_type = validate_upload(filename, data)
    digest = hashlib.sha256(data).hexdigest()
    async with SessionLocal() as db:
        existing = await db.scalar(select(Document).where(Document.content_hash == digest,
                                                          Document.user_id == LOCAL_USER_ID))
        if existing and existing.status != "failed":
            return existing, False
        if existing:
            await db.delete(existing)
            await db.flush()
        doc = Document(filename=filename, file_type=file_type, file_size=len(data), content_hash=digest,
                       status="pending", stage="Queued")
        db.add(doc)
        await db.commit()
        await db.refresh(doc, ["datasets"])
        return doc, True


async def _update(document_id: str, **values) -> None:
    async with SessionLocal() as db:
        doc = await db.get(Document, document_id)
        if doc:
            for key, value in values.items():
                setattr(doc, key, value)
            await db.commit()


async def process(document_id: str, data: bytes) -> None:
    """Index a registered document, recording each stage. Failures are stored on the document."""
    async with SessionLocal() as db:
        doc = await db.get(Document, document_id)
        filename, file_type = doc.filename, doc.file_type
    created: list[dict] = []
    async with _ingest_lock:
        try:
            await _update(document_id, status="indexing", stage="Extracting text")
            content = await asyncio.to_thread(extract, file_type, data)
            chunks = chunk_pages(content.pages)
            await _update(document_id, stage=f"Embedding {len(chunks)} passages", page_count=content.page_count)
            vectors = await ollama.embed([f"{filename}\n{c['text']}" for c in chunks])
            stem = PurePath(filename).stem
            for table in content.tables:
                created.append(await asyncio.to_thread(datasets.create_table, stem, table))
            async with SessionLocal() as db:
                doc = await db.get(Document, document_id)
                if doc is None:
                    raise AppError("The document was deleted while it was being indexed.")
                db.add_all(DocumentChunk(document_id=document_id, chunk_index=i, page_number=c["page_number"],
                                         text=c["text"], embedding=v, meta={"filename": filename})
                           for i, (c, v) in enumerate(zip(chunks, vectors, strict=True)))
                db.add_all(Dataset(document_id=document_id, **t) for t in created)
                doc.status, doc.stage, doc.chunk_count = "indexed", "", len(chunks)
                doc.meta = {"characters": sum(len(t) for _, t in content.pages), "tables": len(created)}
                await db.commit()
            logger.info("document indexed", extra={"document_id": document_id, "chunks": len(chunks),
                                                   "tables": len(created)})
        except Exception as exc:
            logger.exception("ingestion failed", extra={"document_id": document_id})
            for table in created:
                await asyncio.to_thread(datasets.drop_table, table["table_name"])
            message = str(exc) if isinstance(exc, AppError) else "Unexpected error while indexing. See the server log."
            await _update(document_id, status="failed", stage="", error=message)


async def delete(document_id: str) -> bool:
    """Remove a document, its passages, and its datasets."""
    async with SessionLocal() as db:
        doc = await db.get(Document, document_id)
        if not doc:
            return False
        tables = [d.table_name for d in doc.datasets]
        await db.delete(doc)
        await db.commit()
    for name in tables:
        await asyncio.to_thread(datasets.drop_table, name)
    return True
