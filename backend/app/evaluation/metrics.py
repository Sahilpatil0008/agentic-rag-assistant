"""Deterministic scoring against reviewed ground truth. No model grades another model here."""
import re

from app.agents.writer import extract_claims


def _norm(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text.lower())
    return re.sub(r"\s+", " ", re.sub(r"[*_`]", "", text))


def abstained(answer: str, status: str) -> bool:
    """True if the system declined to answer. Applied identically to both systems."""
    if status == "insufficient":
        return True
    claims = extract_claims(answer)
    return bool(claims) and all(c.kind == "absence" for c in claims)


def fact_present(answer: str, alternatives: list[str]) -> bool:
    text = _norm(answer)
    return any(re.search(rf"(?<![\w.]){re.escape(_norm(a))}(?!\w|\.\d)", text) for a in alternatives)


def accuracy(question: dict, answer: str, status: str) -> float:
    """Share of required facts stated. Unanswerable questions score 1 only when the system declines."""
    if question["category"] == "insufficient":
        return float(abstained(answer, status))
    if abstained(answer, status):
        return 0.0
    facts = question["facts"]
    return sum(fact_present(answer, f) for f in facts) / len(facts)


def _files(evidence: dict) -> set[str]:
    return set(evidence["meta"].get("files", evidence["source_name"]).split(", "))


def _is_gold(evidence: dict, gold: set[str]) -> bool:
    if evidence["source_type"] == "web":
        return "web" in gold
    return bool(_files(evidence) & gold)


def citation_precision(question: dict, cited: list[dict]) -> float | None:
    """Share of cited evidence that comes from a source known to hold the answer."""
    gold = set(question.get("sources", []))
    return sum(_is_gold(e, gold) for e in cited) / len(cited) if gold and cited else None


def citation_coverage(answer: str, evidence_count: int) -> float | None:
    """Share of factual claims carrying at least one citation to evidence that exists."""
    claims = [c for c in extract_claims(answer) if c.kind != "absence"]
    if not claims:
        return None
    return sum(any(1 <= n <= evidence_count for n in c.citations) for c in claims) / len(claims)


def retrieval_relevance(question: dict, evidence: list[dict]) -> float | None:
    """Share of the sources needed for the answer that reached the answer writer (source recall)."""
    gold = set(question.get("sources", []))
    if not gold:
        return None
    return sum(any(_is_gold(e, {g}) for e in evidence) for g in gold) / len(gold)
