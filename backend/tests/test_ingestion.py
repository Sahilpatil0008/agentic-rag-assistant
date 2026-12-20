"""Tests for ingestion pipeline."""
from app.ingestion.pipeline import validate_file, chunk_pages, clean_text


def test_validate_rejects_bad_type():
    try:
        validate_file("evil.exe", 100)
        assert False, "should have raised"
    except ValueError:
        pass


def test_validate_rejects_oversize():
    try:
        validate_file("big.txt", 999 * 1024 * 1024)
        assert False
    except ValueError:
        pass


def test_chunking_preserves_pages():
    pages = [(1, "hello world " * 200), (2, "second page " * 200)]
    chunks = chunk_pages(pages, chunk_size=500, overlap=50)
    assert len(chunks) >= 2
    assert all("page_number" in c for c in chunks)
    assert chunks[0]["page_number"] == 1


def test_clean_text():
    assert clean_text("a\r\n\r\n\r\nb") == "a\n\nb"
