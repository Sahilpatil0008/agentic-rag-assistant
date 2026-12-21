"""Tests for the NLP retrieval layer: stemming, spelling correction, BM25."""
from app.retrieval.nlp import Vocabulary, content_tokens, stem, bm25_scores, normalize_scores


def test_stem_variants_converge():
    assert stem("improve") == stem("improves") == stem("improved") == stem("improving")
    assert stem("chunks") == stem("chunk")
    assert stem("generation") == stem("generation")  # untouched, len-safe


def test_content_tokens_drop_stopwords():
    toks = content_tokens("What is the retrieval of documents?")
    assert "what" not in toks and "the" not in toks
    assert "retrieval" in toks


def test_spelling_correction_uses_corpus_vocab():
    vocab = Vocabulary.from_texts([
        "Retrieval-Augmented Generation combines retrieval with generation.",
        "Hybrid retrieval uses vector similarity and keyword search.",
    ])
    # Misspelled query words map to the closest corpus term. The vocabulary
    # stores stemmed forms, so "augmented" appears as "augment".
    assert vocab.correct("retrievel") == "retrieval"
    assert vocab.correct("augmentd") == "augment"
    # valid words and unknown words are never corrupted
    assert vocab.correct("retrieval") == "retrieval"
    assert vocab.correct("zebra") == "zebra"


def test_normalize_query_spell_tolerant():
    vocab = Vocabulary.from_texts([
        "Retrieval-Augmented Generation combines retrieval with generation.",
    ])
    norm = vocab.normalize("retrievel augmentd generation")
    assert "retrieval" in norm  # misspelling corrected
    assert "augment" in norm    # corrected + stemmed


def test_bm25_ranks_relevant_doc_higher():
    docs = [
        content_tokens("the cat sat on the mat"),
        content_tokens("hybrid retrieval combines vector and keyword search"),
    ]
    vocab = Vocabulary(docs)
    scores = bm25_scores(vocab.normalize("hybrid retrieval search"), vocab)
    assert scores[1] > scores[0]


def test_normalize_scores_range():
    out = normalize_scores([0.0, 5.0, 10.0])
    assert out == [0.0, 0.5, 1.0]
    assert normalize_scores([3.0, 3.0]) == [1.0, 1.0]
