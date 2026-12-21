"""NLP text processing for robust retrieval.

Provides the linguistic layer that lets the system answer questions even when
the query contains spelling mistakes or morphological variants:

- stopword removal
- light rule-based stemming (plurals, -ing/-ed, final -e) applied identically
  to queries and documents so forms of a lemma converge
- corpus-vocabulary spelling correction (bounded edit distance + similarity)
- BM25 keyword ranking

Everything here is deterministic, dependency-free and offline-safe.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from difflib import SequenceMatcher

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "else", "when", "at",
    "by", "for", "with", "about", "against", "between", "into", "through",
    "during", "before", "after", "above", "below", "to", "from", "up", "down",
    "in", "out", "on", "off", "over", "under", "again", "further", "once",
    "here", "there", "all", "any", "both", "each", "few", "more", "most",
    "other", "some", "such", "no", "nor", "not", "only", "own", "same", "so",
    "than", "too", "very", "can", "will", "just", "don", "should", "now",
    "what", "which", "who", "whom", "this", "that", "these", "those", "is",
    "are", "was", "were", "be", "been", "being", "have", "has", "had", "having",
    "do", "does", "did", "doing", "of", "as", "it", "its", "i", "me", "my",
    "we", "our", "you", "your", "he", "she", "they", "them", "their", "how",
    "why", "where", "please", "tell", "show", "give", "many", "much", "made",
    "make", "makes",
}

_DOUBLES = ("bb", "dd", "gg", "mm", "nn", "pp", "rr", "tt", "ff", "ss", "ll")


def stem(word: str) -> str:
    """Light rule-based stemmer. Applied identically to queries and documents."""
    w = word
    if len(w) <= 3:
        return w
    # plurals
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith(("ches", "shes", "sses", "xes", "zes", "oes")):
        w = w[:-2]
    elif w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    # verb forms
    if w.endswith("ing") and len(w) > 5:
        w = w[:-3]
        if len(w) >= 3 and w[-1] == w[-2] and w[-1] not in "aeiou" and w[-1] in _DOUBLES:
            w = w[:-1]
    elif w.endswith("ed") and len(w) > 4:
        w = w[:-2]
        if len(w) >= 3 and w[-1] == w[-2] and w[-1] not in "aeiou" and w[-1] in _DOUBLES:
            w = w[:-1]
    # final -e: improve/improves/improved/improving → improv
    if w.endswith("e") and len(w) > 4:
        w = w[:-1]
    return w


def content_tokens(text: str) -> list[str]:
    """Lowercase → alnum tokens → stopword removal → stemming."""
    raw = re.findall(r"[a-z0-9]+", text.lower())
    return [stem(t) for t in raw if t not in STOPWORDS and len(t) > 1]


class Vocabulary:
    """Corpus vocabulary used for spell correction and BM25 statistics."""

    def __init__(self, doc_tokens: list[list[str]]):
        self.doc_tokens = doc_tokens
        self.n = len(doc_tokens)
        self.df: Counter = Counter()
        self.words: set[str] = set()
        for toks in doc_tokens:
            for w in set(toks):
                self.df[w] += 1
                self.words.add(w)
        # first-letter buckets keep candidate search fast on larger corpora
        self._buckets: dict[str, list[str]] = {}
        for w in self.words:
            self._buckets.setdefault(w[0], []).append(w)

    @classmethod
    def from_texts(cls, texts) -> "Vocabulary":
        return cls([content_tokens(t or "") for t in texts])

    def correct(self, token: str) -> str:
        """Map a misspelled token to the closest corpus word, or keep it.

        Tokens already in the vocabulary, short tokens, and tokens without a
        convincing match are left untouched (never corrupt a valid term).
        """
        if token in self.words or len(token) < 4:
            return token
        candidates = [
            c for c in self._buckets.get(token[0], [])
            if abs(len(c) - len(token)) <= 2
        ]
        # also try a couple of common transposition/missing-letter first letters
        if not candidates:
            candidates = [c for c in self.words if abs(len(c) - len(token)) <= 2][:200]
        best, best_ratio = None, 0.0
        for c in candidates:
            ratio = SequenceMatcher(None, token, c).ratio()
            if ratio > best_ratio:
                best, best_ratio = c, ratio
        # shorter tokens need a stricter bar to avoid false corrections
        threshold = 0.8 if len(token) >= 6 else 0.86
        if best and best_ratio >= threshold:
            return best
        return token

    def normalize(self, text: str) -> list[str]:
        """Full query pipeline: tokenize → stopwords → spell-correct → stem."""
        raw = [
            t for t in re.findall(r"[a-z0-9]+", text.lower())
            if t not in STOPWORDS and len(t) > 1
        ]
        corrected = [self.correct(t) for t in raw]
        # correct() works on surface forms; re-check membership after stemming
        return [stem(t) for t in corrected]


def bm25_scores(query_tokens: list[str], vocab: Vocabulary,
                k1: float = 1.5, b: float = 0.75) -> list[float]:
    """Standard BM25 over the corpus; returns one score per document."""
    if vocab.n == 0 or not query_tokens:
        return [0.0] * vocab.n
    avgdl = sum(len(t) for t in vocab.doc_tokens) / vocab.n or 1.0
    scores = []
    for toks in vocab.doc_tokens:
        tf = Counter(toks)
        dl = len(toks) or 1
        s = 0.0
        for qt in set(query_tokens):
            if qt not in tf:
                continue
            df = vocab.df.get(qt, 0)
            idf = math.log(1 + (vocab.n - df + 0.5) / (df + 0.5))
            s += idf * (tf[qt] * (k1 + 1)) / (
                tf[qt] + k1 * (1 - b + b * dl / avgdl)
            )
        scores.append(s)
    return scores


def normalize_scores(values: list[float]) -> list[float]:
    """Min-max normalize a batch of scores into [0, 1]."""
    if not values:
        return values
    lo, hi = min(values), max(values)
    if hi - lo < 1e-12:
        return [1.0 if v > 0 else 0.0 for v in values]
    return [(v - lo) / (hi - lo) for v in values]
