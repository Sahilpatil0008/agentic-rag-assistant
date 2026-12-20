"""Evaluation harness: runs agentic vs baseline over the dataset, scores outputs.

Accuracy = fraction of expected keywords present in the answer (deterministic,
human-reviewed ground truth keywords). Citation precision/coverage computed from
real citation markers vs retrieved evidence IDs.
"""
import json
import re
import time
from pathlib import Path
from sqlalchemy.orm import Session
from app.graph.workflow import run_research
from app.evaluation.baseline import baseline_rag
from app.database.models import EvaluationResult

def _find_dataset() -> Path:
    """Locate eval_questions.json locally or inside the container image."""
    for p in [Path(__file__).resolve().parent, *Path(__file__).resolve().parents]:
        for cand in (p / "evaluation" / "datasets" / "eval_questions.json",
                     p / "datasets" / "eval_questions.json"):
            if cand.exists():
                return cand
    return Path(__file__).resolve().parents[3] / "evaluation" / "datasets" / "eval_questions.json"


DATASET = _find_dataset()


def load_dataset() -> list[dict]:
    return json.loads(DATASET.read_text())


def score_answer(answer: str, expected_keywords: list[str]) -> float:
    if not expected_keywords:
        return 0.0
    a = answer.lower()
    hits = sum(1 for k in expected_keywords if k.lower() in a)
    return hits / len(expected_keywords)


def citation_metrics(answer: str, evidence: list[dict]) -> tuple[float, float]:
    valid = {e["id"][:8] for e in evidence}
    cited = set(re.findall(r"\[([0-9a-f]{8})\]", answer))
    if not cited:
        return 0.0, 0.0
    precision = len(cited & valid) / len(cited)
    coverage = len(cited & valid) / len(valid) if valid else 0.0
    return precision, coverage


def run_evaluation(db: Session, system: str = "both", category: str | None = None,
                   limit: int | None = None) -> dict:
    questions = load_dataset()
    if category:
        questions = [q for q in questions if q.get("category") == category]
    if limit:
        questions = questions[:limit]
    results = []
    for q in questions:
        if system in ("agentic", "both"):
            t0 = time.time()
            state = run_research(q["question"], ["documents", "database"], f"eval-{q['id']}", "eval")
            latency = int((time.time() - t0) * 1000)
            acc = score_answer(state.get("answer", ""), q.get("expected_keywords", []))
            prec, cov = citation_metrics(state.get("answer", ""), state.get("evidence", []))
            row = EvaluationResult(question_id=q["id"], question=q["question"], category=q.get("category", ""),
                                   system="agentic", answer=state.get("answer", "")[:2000], accuracy=acc,
                                   citation_precision=prec, citation_coverage=cov,
                                   retrieval_relevance=acc, latency_ms=latency,
                                   tokens=state.get("input_tokens", 0) + state.get("output_tokens", 0),
                                   cost_usd=state.get("cost_usd", 0.0),
                                   tool_calls=state.get("tool_calls", 0),
                                   retries=sum(state.get("retries", {}).values()))
            db.add(row)
            results.append({"question_id": q["id"], "system": "agentic", "accuracy": acc})
        if system in ("baseline", "both"):
            res = baseline_rag(db, q["question"])
            acc = score_answer(res["answer"], q.get("expected_keywords", []))
            prec, cov = citation_metrics(res["answer"], res["evidence"])
            row = EvaluationResult(question_id=q["id"], question=q["question"], category=q.get("category", ""),
                                   system="baseline", answer=res["answer"][:2000], accuracy=acc,
                                   citation_precision=prec, citation_coverage=cov,
                                   retrieval_relevance=acc, latency_ms=res["latency_ms"],
                                   tokens=res["tokens"], cost_usd=res["cost_usd"],
                                   tool_calls=res["tool_calls"], retries=0)
            db.add(row)
            results.append({"question_id": q["id"], "system": "baseline", "accuracy": acc})
    db.commit()
    return {"evaluated": len(results), "results": results}
