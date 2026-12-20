"""Seed script: load sample documents + CSV datasets into the database.

Usage: python -m app.utils.seed
"""
import csv
from pathlib import Path
from sqlalchemy import text
from app.database.session import SessionLocal, init_db
from app.database.models import Document, DocumentChunk
from app.ingestion.pipeline import extract_pages, chunk_pages, content_hash, new_id
from app.services.embeddings import embed_texts

def _find_up(start: Path, name: str) -> Path:
    """Walk up from this file until a directory containing `name` is found."""
    for p in [start, *start.parents]:
        if (p / name).exists():
            return p
    return start.parents[3]  # fallback: repo root in local dev layout


ROOT = _find_up(Path(__file__).resolve().parent, "sample_data")
SAMPLE = ROOT / "sample_data"


def seed_documents(db):
    for path in sorted((SAMPLE / "documents").glob("*.txt")):
        data = path.read_bytes()
        digest = content_hash(data)
        if db.query(Document).filter(Document.content_hash == digest).first():
            print(f"skip (duplicate): {path.name}")
            continue
        doc_id = new_id()
        doc = Document(id=doc_id, filename=path.name, file_type="txt",
                       file_size=len(data), status="indexing", content_hash=digest)
        db.add(doc)
        db.commit()
        chunks = chunk_pages(extract_pages(path.name, data))
        embs = embed_texts([c["text"] for c in chunks])
        for i, (c, e) in enumerate(zip(chunks, embs)):
            db.add(DocumentChunk(document_id=doc_id, chunk_index=i, page_number=c["page_number"],
                                 text=c["text"], embedding=e, metadata_json={"filename": path.name}))
        doc.chunk_count = len(chunks)
        doc.status = "indexed"
        db.commit()
        print(f"indexed: {path.name} ({len(chunks)} chunks)")


def seed_datasets(db):
    mapping = {"sample_sales.csv": "sample_sales", "sample_products.csv": "sample_products",
               "sample_customers.csv": "sample_customers"}
    for fname, table in mapping.items():
        path = SAMPLE / "datasets" / fname
        if not path.exists():
            continue
        rows = list(csv.DictReader(path.open()))
        if not rows:
            continue
        cols = list(rows[0].keys())
        col_defs = ", ".join(f'"{c}" TEXT' for c in cols)
        db.execute(text(f'DROP TABLE IF EXISTS "{table}"'))
        db.execute(text(f'CREATE TABLE "{table}" ({col_defs})'))
        for r in rows:
            placeholders = ", ".join(f":{c}" for c in cols)
            db.execute(text(f'INSERT INTO "{table}" ({", ".join(cols)}) VALUES ({placeholders})'), r)
        db.commit()
        print(f"seeded table {table} ({len(rows)} rows)")


def main():
    init_db()
    db = SessionLocal()
    try:
        seed_documents(db)
        seed_datasets(db)
    finally:
        db.close()
    print("Seed complete.")


if __name__ == "__main__":
    main()
