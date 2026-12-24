"""Evidence grader and query rewriter.

The score combines measured signals (retrieval relevance, term coverage, source reliability, recency) with a model
judgement on whether the question is actually answered. It is a routing signal, not a probability of truth: every
claim is checked again after the answer is written.
"""
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, create_model

from app.agents.planner import source_catalog
from app.agents.prompts import messages, with_evidence
from app.core.config import settings
from app.core.errors import BudgetExceeded, ModelOutputError
from app.retrieval.nlp import content_tokens
from app.retrieval.search import term_coverage
from app.services.run_context import RunContext

_TIME_SENSITIVE = re.compile(r"\b(latest|current|currently|recent|recently|today|now|newest|this (year|month))\b", re.I)
_TRUSTED_DOMAIN = re.compile(r"(\.gov|\.edu|\.ac)(\.[a-z]{2})?$|(^|\.)(wikipedia|who|un|europa|ieee|nature|python)\.")


class Grade(BaseModel):
    evidence_score: float = Field(ge=0, le=1)
    relevance_score: float = Field(ge=0, le=1)
    coverage_score: float = Field(ge=0, le=1)
    reliability_score: float = Field(ge=0, le=1)
    recency_score: float | None = None
    confidence: Literal["high", "medium", "low"]
    sufficient: bool
    missing_information: str = ""
    retry_recommended: bool
    explanation: str
    finding: str = ""


class Judgement(BaseModel):
    found: str = Field(description="What the evidence says in answer to the question")
    sufficient: bool
    missing: str


def source_reliability(item: dict) -> float:
    if item["source_type"] == "database":
        return 0.95
    if item["source_type"] == "document":
        return 0.9
    return 0.8 if _TRUSTED_DOMAIN.search(item.get("meta", {}).get("domain") or "") else 0.55


def recency(items: list[dict]) -> float:
    """Best recency among web items: 1.0 within a year, falling to 0.2 after five; 0.5 when undated."""
    scores = []
    for item in items:
        year = re.match(r"(\d{4})", str(item.get("meta", {}).get("published") or ""))
        age = date.today().year - int(year.group(1)) if year else None
        scores.append(0.5 if age is None else max(0.2, 1.0 - 0.2 * max(0, age - 1)))
    return max(scores, default=0.5)


def grounded_finding(found: str, items: list[dict]) -> str:
    """Keep the model's summary only if it repeats something from the evidence.

    Later sub-questions are built from it, and small models sometimes return a placeholder such as "text". A
    single-row database result can state its own values instead.
    """
    words = set(content_tokens(found))
    rows, columns = items[0]["meta"].get("rows") or [], items[0]["meta"].get("columns") or []
    if items[0]["source_type"] == "database" and len(rows) == 1:
        names = set(content_tokens(" ".join(v for v in rows[0] if isinstance(v, str) and not v[:1].isdigit())))
        values = names or set(content_tokens(" ".join(str(v) for v in rows[0])))
        if not words & values:
            return ", ".join(f"{c.replace('_', ' ')} {v}" for c, v in zip(columns, rows[0], strict=False))
        return found
    return found if words & set(content_tokens(" ".join(i["text"] for i in items))) else ""


async def grade(ctx: RunContext, question: str, items: list[dict], known: list[str] | None = None) -> Grade:
    """Grade the evidence collected for one sub-question. `known` holds answers already found and verified as evidence."""
    if not items:
        return Grade(evidence_score=0, relevance_score=0, coverage_score=0, reliability_score=0, confidence="low",
                     sufficient=False, retry_recommended=True, missing_information="Nothing was retrieved.",
                     explanation="The search returned no results.")
    is_database = items[0]["source_type"] == "database"
    relevance = max(i["retrieval_score"] for i in items)
    coverage = 1.0 if is_database else term_coverage(content_tokens(question), " ".join(i["text"] for i in items))
    reliability = max(source_reliability(i) for i in items)
    fresh = recency(items) if items[0]["source_type"] == "web" and _TIME_SENSITIVE.search(question) else None

    judgement: Judgement | None = None
    note = ""
    established = f"Already established by other evidence, so do not require it here: {'; '.join(known)}\n" if known else ""
    if relevance >= settings.min_relevance:
        try:
            judgement = await ctx.llm_json(with_evidence(items, (
                f"Decide whether the evidence answers this question: {question}\n{established}"
                "- found: what the evidence states that answers it, at most 30 words with the key names and numbers. "
                "Write 'nothing' if it does not answer it.\n"
                "- sufficient: true only if the evidence directly states the answer. Being on a similar topic is not "
                "enough. For a database result, the SQL must match what was asked.\n"
                "- missing: what is still needed, at most 15 words, or an empty string.")), Judgement, 160)
        except (BudgetExceeded, ModelOutputError) as exc:
            note = f" Graded from measured signals only: {exc}."
    else:
        note = f" Relevance is below the {settings.min_relevance:.2f} floor, so no model judgement was needed."

    signals = 0.45 * relevance + 0.30 * coverage + 0.25 * reliability
    if fresh is not None:
        signals = 0.8 * signals + 0.2 * fresh
    if judgement is None:
        score = signals if relevance >= settings.min_relevance else 0.5 * signals
        sufficient = relevance >= 0.6 and coverage >= 0.6
        missing, finding = "" if sufficient else "No passage closely matches the question.", ""
    else:
        sufficient = judgement.sufficient
        score = 0.5 * signals + (0.5 if sufficient else 0.0)
        missing, finding = judgement.missing, grounded_finding(judgement.found, items) if sufficient else ""
    sufficient = sufficient and score >= settings.evidence_threshold
    confidence = "high" if sufficient and score >= 0.8 else "medium" if sufficient else "low"
    parts = f"relevance {relevance:.2f}, term coverage {coverage:.2f}, source reliability {reliability:.2f}"
    if fresh is not None:
        parts += f", recency {fresh:.2f}"
    verdict = "The evidence answers the question" if sufficient else "The evidence does not answer the question"
    return Grade(evidence_score=round(score, 3), relevance_score=round(relevance, 3),
                 coverage_score=round(coverage, 3), reliability_score=round(reliability, 3), recency_score=fresh,
                 confidence=confidence, sufficient=sufficient, retry_recommended=not sufficient,
                 missing_information="" if sufficient else missing, finding=finding,
                 explanation=f"{verdict} ({parts}).{note}")


def item_grade(item: dict, question: str) -> float:
    """Grade a single evidence item, stored with it for display."""
    coverage = 1.0 if item["source_type"] == "database" else term_coverage(content_tokens(question), item["text"])
    return round(0.6 * item["retrieval_score"] + 0.2 * coverage + 0.2 * source_reliability(item), 3)


async def rewrite(ctx: RunContext, task: dict, catalog: dict) -> tuple[str, str]:
    """Choose a new query, and a different source if that is more promising. Never repeats a failed attempt."""
    tried = {(t["source"], t["query"].lower()) for t in task["tried"]}
    sources = list(catalog)
    try:
        schema = create_model("RewrittenQuery", query=(str, ...), source=(Literal[tuple(sources)], ...))
        attempts = "\n".join(f"- {t['source']}: {t['query']}" for t in task["tried"])
        out = await ctx.llm_json(messages(
            f"Sources available:\n{source_catalog(catalog)}\n\nQuestion: {task['question']}\n"
            f"Searches that failed:\n{attempts}\nStill missing: {task['grade'].get('missing_information') or 'the answer'}"
            "\n\nTASK: Write a better search query with different wording, synonyms or the key terms, keeping the same "
            "meaning. Choose the source most likely to hold the answer; switch if the last one clearly lacks it."),
            schema, 100)
        query, source = " ".join(out.query.split()), out.source
    except (BudgetExceeded, ModelOutputError):
        query, source = " ".join(content_tokens(task["question"])), task["source"]
    if (source, query.lower()) in tried or not query:
        used = {t["source"] for t in task["tried"]}
        source = next((s for s in sources if s not in used), source)
        query = task["question"] if (source, task["question"].lower()) not in tried \
            else " ".join(content_tokens(task["question"]))
    return query, source
