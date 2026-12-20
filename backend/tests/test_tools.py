"""Tests for tools: SQL safety, web search config error, grader."""
from app.tools.database_query import validate_query
from app.agents.grader import _lexical_grade


def test_sql_rejects_delete():
    try:
        validate_query("DELETE FROM sample_sales")
        assert False
    except ValueError:
        pass


def test_sql_rejects_multi_statement():
    try:
        validate_query("SELECT * FROM sample_sales; DROP TABLE sample_sales")
        assert False
    except ValueError:
        pass


def test_sql_accepts_select():
    assert validate_query("SELECT * FROM sample_sales LIMIT 5").startswith("SELECT")


def test_grader_empty_evidence_retries():
    g = _lexical_grade("What is RAG?", [])
    assert g.retry_recommended is True
    assert g.evidence_score == 0.0


def test_grader_good_evidence():
    ev = [{"text": "Retrieval-Augmented Generation combines retrieval with generation using a language model and knowledge base."}]
    g = _lexical_grade("What is Retrieval-Augmented Generation?", ev)
    assert g.evidence_score > 0.3
