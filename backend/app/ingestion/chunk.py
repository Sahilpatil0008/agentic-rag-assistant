"""Sentence-aware chunking. Tabular chunks repeat the header so each one stands alone."""
import re

from app.core.config import settings

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


def split_sentences(text: str) -> list[str]:
    out: list[str] = []
    for paragraph in re.split(r"\n+", text):
        out += [s.strip() for s in _SENTENCE.split(paragraph) if s.strip()]
    return out


def _is_table_text(lines: list[str]) -> bool:
    return len(lines) > 2 and sum(" | " in line for line in lines) > 0.8 * len(lines)


def _pack(units: list[str], size: int, overlap: int, joiner: str, header: str = "") -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    length = len(header)
    for unit in units:
        if current and length + len(unit) > size:
            chunks.append(joiner.join(([header] if header else []) + current))
            tail: list[str] = []
            while current and overlap and sum(map(len, tail)) + len(current[-1]) <= overlap:
                tail.insert(0, current.pop())
            current, length = tail, len(header) + sum(map(len, tail))
        current.append(unit)
        length += len(unit) + len(joiner)
    if current:
        chunks.append(joiner.join(([header] if header else []) + current))
    return chunks


def chunk_text(text: str, size: int | None = None, overlap: int | None = None) -> list[str]:
    """Split text into chunks of roughly `size` characters without cutting sentences or table rows."""
    size = size or settings.chunk_size
    overlap = settings.chunk_overlap if overlap is None else overlap
    lines = [line for line in text.split("\n") if line.strip()]
    if not lines:
        return []
    if _is_table_text(lines):
        return _pack(lines[1:], size, 0, "\n", header=lines[0])
    units: list[str] = []
    for paragraph in re.split(r"\n+", text):
        sentences = [s for s in _SENTENCE.split(paragraph.strip()) if s]
        for i, sentence in enumerate(sentences):
            pieces = [sentence[j:j + size] for j in range(0, len(sentence), size)]
            if i == len(sentences) - 1:
                pieces[-1] += "\n"
            units += pieces
    return [re.sub(r"\n +", "\n", c).strip() for c in _pack(units, size, overlap, " ")]


def chunk_pages(pages: list[tuple[int | None, str]], size: int | None = None,
                overlap: int | None = None) -> list[dict]:
    return [{"page_number": n, "text": c} for n, text in pages for c in chunk_text(text, size, overlap)]
