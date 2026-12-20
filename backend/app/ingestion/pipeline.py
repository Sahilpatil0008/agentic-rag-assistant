"""Document ingestion: validation, extraction (PDF/DOCX/TXT/CSV), cleaning, chunking."""
import csv
import hashlib
import io
import re
import uuid
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)
ALLOWED_EXT = {".pdf", ".docx", ".txt", ".csv", ".md"}


def validate_file(filename: str, size_bytes: int) -> str:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXT:
        raise ValueError(f"Unsupported file type '{ext}'. Allowed: {sorted(ALLOWED_EXT)}")
    if size_bytes > settings.max_document_mb * 1024 * 1024:
        raise ValueError(f"File exceeds {settings.max_document_mb}MB limit")
    if size_bytes == 0:
        raise ValueError("Empty file")
    return ext


def extract_pages(filename: str, data: bytes) -> list[tuple[int | None, str]]:
    """Return list of (page_number, text)."""
    ext = "." + filename.rsplit(".", 1)[-1].lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        pages = []
        for i, page in enumerate(reader.pages, start=1):
            pages.append((i, page.extract_text() or ""))
        return pages
    if ext == ".docx":
        import docx
        doc = docx.Document(io.BytesIO(data))
        text = "\n".join(p.text for p in doc.paragraphs)
        return [(None, text)]
    if ext == ".csv":
        text = data.decode("utf-8", errors="replace")
        reader = csv.reader(io.StringIO(text))
        rows = [" | ".join(r) for r in reader if any(c.strip() for c in r)]
        return [(None, "\n".join(rows))]
    # txt / md
    return [(None, data.decode("utf-8", errors="replace"))]


def clean_text(text: str) -> str:
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_pages(pages: list[tuple[int | None, str]], chunk_size: int | None = None,
                overlap: int | None = None) -> list[dict]:
    """Chunk text preserving page numbers. Each chunk: {page_number, text}."""
    size = chunk_size or settings.chunk_size
    ov = overlap if overlap is not None else settings.chunk_overlap
    chunks = []
    for page_no, raw in pages:
        text = clean_text(raw)
        if not text:
            continue
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            piece = text[start:end].strip()
            if piece:
                chunks.append({"page_number": page_no, "text": piece})
            if end >= len(text):
                break
            start = end - ov
    return chunks


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def new_id() -> str:
    return str(uuid.uuid4())
