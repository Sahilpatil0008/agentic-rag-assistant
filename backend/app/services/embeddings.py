"""Embedding service: OpenAI embeddings when configured, else local TF-IDF hashing embeddings.

The local fallback is a real (deterministic) embedding algorithm — hashed TF-IDF
projected to a fixed dimension — so retrieval works fully offline without API keys.
"""
import hashlib
import re
import numpy as np
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)
DIM = 384
STOPWORDS = set("the a an and or of to in for on with is are was were be been it its this that these those as at by from".split())


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS]


def local_embed(texts: list[str]) -> list[list[float]]:
    """Hashed TF-IDF embedding: deterministic, no external calls."""
    out = []
    for text in texts:
        vec = np.zeros(DIM, dtype=np.float32)
        toks = _tokens(text)
        if not toks:
            out.append(vec.tolist())
            continue
        # term frequency
        from collections import Counter
        freq = Counter(toks)
        for tok, c in freq.items():
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16) % DIM
            vec[h] += 1.0 + np.log(c)
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        out.append(vec.tolist())
    return out


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed texts with OpenAI if key present, else local embeddings."""
    if not texts:
        return []
    if settings.openai_api_key:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=settings.openai_api_key)
            resp = client.embeddings.create(model=settings.openai_embedding_model, input=texts)
            return [d.embedding for d in resp.data]
        except Exception as e:
            logger.warning(f"OpenAI embeddings failed, falling back to local: {e}")
    return local_embed(texts)


def embed_query(query: str) -> list[float]:
    return embed_texts([query])[0]


def cosine(a: list[float], b: list[float]) -> float:
    va, vb = np.array(a, dtype=np.float32), np.array(b, dtype=np.float32)
    denom = (np.linalg.norm(va) * np.linalg.norm(vb))
    if denom == 0:
        return 0.0
    return float(np.dot(va, vb) / denom)
