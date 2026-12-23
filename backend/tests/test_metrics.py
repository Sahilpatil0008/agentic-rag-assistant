import json

from app.core.config import settings
from app.evaluation import metrics

Q = {"category": "simple", "facts": [["30 days", "thirty days"], ["15 percent", "15%"]], "sources": ["a.txt"]}


def test_accuracy_counts_required_facts():
    assert metrics.accuracy(Q, "**30 days**, with a 15% fee [1].", "completed") == 1
    assert metrics.accuracy(Q, "It is 30 days [1].", "completed") == 0.5
    assert metrics.accuracy(Q, "It is 130 days [1].", "completed") == 0


def test_abstaining_is_right_only_for_unanswerable_questions():
    declined = "The passages do not contain enough information."
    assert metrics.accuracy(Q, declined, "insufficient") == 0
    assert metrics.accuracy({"category": "insufficient", "facts": []}, declined, "completed") == 1
    assert metrics.accuracy({"category": "insufficient", "facts": []}, "It was Bob [1].", "completed") == 0


def test_citation_metrics():
    cited = [{"source_type": "document", "source_name": "a.txt", "meta": {}},
             {"source_type": "document", "source_name": "b.txt", "meta": {}}]
    assert metrics.citation_precision(Q, cited) == 0.5
    assert metrics.retrieval_relevance(Q, cited) == 1
    assert metrics.citation_coverage("Desks are oak [1]. Chairs are ash.", 1) == 0.5


def test_question_set_is_complete_and_well_formed():
    questions = json.loads((settings.evaluation_dir / "datasets" / "eval_questions.json").read_text("utf-8"))
    assert len(questions) >= 30 and len({q["id"] for q in questions}) == len(questions)
    assert {q["category"] for q in questions} == {"simple", "multi-hop", "cross-source", "database", "insufficient"}
    files = {p.name for p in settings.sample_dir.rglob("*") if p.is_file()} | {"web"}
    for q in questions:
        assert set(q["sources"]) <= files, q["id"]
        assert (q["category"] == "insufficient") == (not q["facts"]), q["id"]
