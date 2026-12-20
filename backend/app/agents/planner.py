"""Research Planner: classifies complexity and produces a structured research plan.

Uses the LLM when configured; falls back to deterministic heuristics offline.
"""
import json
import re
from app.services.llm_service import LLMService
from app.core.logging_config import get_logger

logger = get_logger(__name__)

MULTI_HOP_SIGNALS = [
    " and ", " compare", " versus", " vs ", " difference", " both", " each",
    " how does", " why does", " relationship", " impact of", " effects of",
    " what are the causes", " steps to", " pros and cons", " advantages and",
]


def heuristic_plan(question: str, max_sub: int = 5) -> dict:
    q = question.lower()
    is_multi = any(s in q for s in MULTI_HOP_SIGNALS) or len(question.split()) > 14
    if not is_multi:
        return {
            "complexity": "simple", "is_multi_hop": False,
            "sub_questions": [{"question": question, "source_preference": "auto",
                               "expected_evidence": "directly relevant passages"}],
            "rationale": "Single-fact question; direct retrieval is sufficient.",
        }
    # Split on conjunctions / punctuation into independent sub-questions
    parts = re.split(r"\?\s*|\band\b|\bvs\b|\bversus\b", question, flags=re.I)
    parts = [p.strip() for p in parts if len(p.strip()) > 8]
    if len(parts) < 2:
        parts = [question]
    subs = []
    for p in parts[:max_sub]:
        subs.append({
            "question": p if p.endswith("?") else p + "?",
            "source_preference": "auto",
            "expected_evidence": "evidence supporting this sub-question",
        })
    return {
        "complexity": "multi-hop", "is_multi_hop": True,
        "sub_questions": subs,
        "rationale": "Question contains multiple information needs; decomposed for parallel retrieval.",
    }


def plan_research(llm: LLMService, question: str, max_sub: int = 5) -> dict:
    """Generate a research plan. LLM path when available, heuristic path otherwise."""
    if llm.mode == "openai":
        system = ("You are a research planner. Return ONLY JSON with keys: complexity "
                  "('simple'|'multi-hop'), is_multi_hop (bool), sub_questions (list of "
                  "{question, source_preference ('documents'|'web'|'database'|'auto'), "
                  "expected_evidence}), rationale.")
        user = f"Question: {question}\nMax sub-questions: {max_sub}"
        try:
            raw = llm.chat(system, user, max_tokens=800)
            data = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
            data["sub_questions"] = data.get("sub_questions", [])[:max_sub]
            return data
        except Exception as e:
            logger.warning(f"LLM planning failed, using heuristics: {e}")
    return heuristic_plan(question, max_sub)
