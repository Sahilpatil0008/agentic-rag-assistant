"""File validation and text/table extraction for PDF, DOCX, TXT, Markdown and CSV."""
import csv
import io
import re
import zipfile
from dataclasses import dataclass, field

from app.core.config import settings
from app.core.errors import IngestionError

SUPPORTED = ("pdf", "docx", "txt", "md", "csv")
MAX_DOCX_UNPACKED = 200 * 1024 * 1024


@dataclass
class Table:
    header: list[str]
    rows: list[list[str]]


@dataclass
class Extracted:
    pages: list[tuple[int | None, str]]
    tables: list[Table] = field(default_factory=list)
    page_count: int | None = None


def validate_upload(filename: str, data: bytes) -> str:
    """Check extension, size and file signature. Returns the file type."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in SUPPORTED:
        raise IngestionError(f"Unsupported file type. Allowed: {', '.join(SUPPORTED)}.")
    if not data:
        raise IngestionError("The file is empty.")
    if len(data) > settings.max_document_mb * 1024 * 1024:
        raise IngestionError(f"The file is larger than the {settings.max_document_mb} MB limit.")
    if ext == "pdf" and b"%PDF-" not in data[:1024]:
        raise IngestionError("This is not a valid PDF file.")
    if ext == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if "word/document.xml" not in z.namelist():
                    raise IngestionError("This is not a valid DOCX file.")
                if sum(i.file_size for i in z.infolist()) > MAX_DOCX_UNPACKED:
                    raise IngestionError("This DOCX expands to an unsafe size.")
        except zipfile.BadZipFile as exc:
            raise IngestionError("This is not a valid DOCX file.") from exc
    if ext in ("txt", "md", "csv") and b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise IngestionError("This looks like a binary file, not text.")
    return ext


def decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def clean_text(text: str) -> str:
    text = re.sub(r"\r\n?", "\n", text).replace("\x00", "")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # words hyphenated across lines
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _merge_tables(raw: list[list[list[str | None]]]) -> list[Table]:
    """Normalise extracted grids and join tables that continue across pages under the same header."""
    merged: list[Table] = []
    for grid in raw:
        rows = [[re.sub(r"\s+", " ", c or "").strip() for c in r] for r in grid]
        rows = [r for r in rows if any(r)]
        if len(rows) < 2 or len(rows[0]) < 2 or not all(rows[0]):
            continue
        header, body = rows[0], rows[1:]
        previous = next((t for t in merged if t.header == header), None)
        if previous:
            previous.rows += body
        else:
            merged.append(Table(header, body))
    return merged


def _extract_pdf(data: bytes) -> Extracted:
    import pdfplumber
    pages, grids = [], []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) > settings.max_pdf_pages:
            raise IngestionError(f"The PDF has more than {settings.max_pdf_pages} pages.")
        for number, page in enumerate(pdf.pages, start=1):
            pages.append((number, page.extract_text() or ""))
            grids += page.extract_tables()
            page.close()
        count = len(pdf.pages)
    return Extracted(pages, _merge_tables(grids), count)


def _extract_docx(data: bytes) -> Extracted:
    import docx
    from docx.table import Table as DocxTable
    document = docx.Document(io.BytesIO(data))
    lines, grids = [], []
    for block in document.iter_inner_content():
        if isinstance(block, DocxTable):
            grid = [[c.text for c in row.cells] for row in block.rows]
            grids.append(grid)
            lines += [" | ".join(c.strip() for c in row) for row in grid]
        elif block.text.strip():
            heading = (block.style.name if block.style else "").startswith("Heading")
            lines.append(f"\n{block.text}" if heading else block.text)
    return Extracted([(None, "\n".join(lines))], _merge_tables(grids))


def _extract_csv(data: bytes) -> Extracted:
    text = decode_text(data)
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]
    if not rows:
        raise IngestionError("The CSV has no rows.")
    header = [h or f"column_{i + 1}" for i, h in enumerate(rows[0])]
    width = len(header)
    body = [(r + [""] * width)[:width] for r in rows[1:]]
    indexed = body[:settings.max_indexed_table_rows]
    lines = [" | ".join(header)] + [" | ".join(r) for r in indexed]
    return Extracted([(None, "\n".join(lines))], [Table(header, body)] if body else [])


def extract(file_type: str, data: bytes) -> Extracted:
    """Extract text pages and tables. Never executes embedded content (macros, scripts, formulas)."""
    try:
        if file_type == "pdf":
            result = _extract_pdf(data)
        elif file_type == "docx":
            result = _extract_docx(data)
        elif file_type == "csv":
            result = _extract_csv(data)
        else:
            result = Extracted([(None, decode_text(data))])
    except IngestionError:
        raise
    except Exception as exc:
        raise IngestionError(f"Could not read this {file_type.upper()} file: {type(exc).__name__}.") from exc
    result.pages = [(n, clean_text(t)) for n, t in result.pages]
    if not any(t for _, t in result.pages):
        raise IngestionError("No text found. Scanned PDFs need OCR before upload.")
    return result
