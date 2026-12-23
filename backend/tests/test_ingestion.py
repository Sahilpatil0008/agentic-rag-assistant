import io
import zipfile

import docx
import pytest

from app.core.errors import IngestionError
from app.ingestion.chunk import chunk_text
from app.ingestion.extract import clean_text, extract, validate_upload
from app.services.datasets import _infer
from tests.conftest import SAMPLES


def test_pdf_keeps_pages_and_joins_table_across_pages():
    out = extract("pdf", (SAMPLES / "documents" / "sales_dataset.pdf").read_bytes())
    assert out.page_count == 2 and [n for n, _ in out.pages] == [1, 2]
    assert len(out.tables) == 1 and len(out.tables[0].rows) == 30


def test_docx_reads_paragraphs_and_tables_in_order():
    d = docx.Document()
    d.add_paragraph("Before the table.")
    t = d.add_table(rows=2, cols=2)
    for cell, text in zip([c for r in t.rows for c in r.cells], ["name", "qty", "Desk", "4"], strict=True):
        cell.text = text
    d.add_paragraph("After the table.")
    buffer = io.BytesIO()
    d.save(buffer)
    out = extract("docx", buffer.getvalue())
    text = out.pages[0][1]
    assert text.index("Before") < text.index("Desk | 4") < text.index("After")
    assert out.tables[0].header == ["name", "qty"]


@pytest.mark.parametrize("raw", [b"a;b\n1;2\n", "a,b\n1,2\n".encode("utf-16"), b"\xef\xbb\xbfa\tb\n1\t2\n"])
def test_csv_delimiters_and_encodings(raw):
    table = extract("csv", raw).tables[0]
    assert (table.header, table.rows) == (["a", "b"], [["1", "2"]])


def _zip(name: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(name, "x")
    return buffer.getvalue()


@pytest.mark.parametrize("name,data", [
    ("run.exe", b"MZ"), ("noextension", b"text"), ("empty.txt", b""), ("fake.pdf", b"hello"), ("fake.docx", b"hello"),
    ("other.docx", _zip("readme.txt")), ("binary.txt", b"\x00\x01\x02")])
def test_rejects_invalid_uploads(name, data):
    with pytest.raises(IngestionError):
        validate_upload(name, data)


def test_scanned_or_blank_documents_are_reported():
    with pytest.raises(IngestionError, match="No text"):
        extract("txt", b"  \n ")


def test_clean_text_joins_hyphenated_words():
    assert clean_text("infor-\nmation  here\r\n\n\n\nnext") == "information here\n\nnext"


def test_chunks_respect_size_sentences_and_overlap():
    sentences = [f"Sentence number {i} has a few words." for i in range(60)]
    chunks = chunk_text(" ".join(sentences), size=300, overlap=60)
    assert all(len(c) <= 360 for c in chunks)
    assert all(c.startswith("Sentence") and c.endswith(".") for c in chunks)
    assert chunks[0].split(". ")[-1].rstrip(".") in chunks[1]
    assert all(any(s in c for c in chunks) for s in sentences)


def test_table_chunks_repeat_the_header():
    table = "\n".join(["id | item"] + [f"{i} | thing {i}" for i in range(100)])
    chunks = chunk_text(table, size=200)
    assert len(chunks) > 1 and all(c.startswith("id | item") for c in chunks)


@pytest.mark.parametrize("values,kind,first", [
    (["1", "2,000", ""], "INTEGER", 1), (["$1.50", "2"], "REAL", 1.5), (["94%", "88%"], "INTEGER", 94),
    (["2026-01-05", "2026-02-01"], "DATE", "2026-01-05"), (["05/01/2026", "28/02/2026"], "DATE", "2026-01-05"),
    (["007", "012"], "TEXT", "007"), (["1", "n/a"], "TEXT", "1")])
def test_column_types(values, kind, first):
    found, convert = _infer(values)
    assert found == kind and convert(values[0]) == first
