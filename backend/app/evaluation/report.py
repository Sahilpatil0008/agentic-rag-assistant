"""Aggregation of stored evaluation results."""
from collections import defaultdict

from app.database.models import EvaluationResult

FIELDS = ("accuracy", "citation_precision", "citation_coverage", "retrieval_relevance", "steps", "tool_calls",
          "retries", "latency_ms", "tokens", "cost_usd")


def _mean(values: list) -> float | None:
    present = [v for v in values if v is not None]
    return round(sum(present) / len(present), 4) if present else None


def summarise(results: list[EvaluationResult]) -> dict:
    """Averages per system, overall and per category. Metrics that do not apply are left out, not counted as zero."""
    out: dict = {}
    for system in sorted({r.system for r in results}):
        rows = [r for r in results if r.system == system]
        groups: dict[str, list] = defaultdict(list)
        for r in rows:
            groups[r.category].append(r)
        out[system] = {"n": len(rows), **{f: _mean([getattr(r, f) for r in rows]) for f in FIELDS},
                       "multi_hop_accuracy": _mean([r.accuracy for r in groups.get("multi-hop", [])]),
                       "fully_correct": sum(r.accuracy == 1 for r in rows),
                       "by_category": {c: {"n": len(g), "accuracy": _mean([r.accuracy for r in g]),
                                           "latency_ms": _mean([r.latency_ms for r in g])}
                                       for c, g in sorted(groups.items())}}
    return out
