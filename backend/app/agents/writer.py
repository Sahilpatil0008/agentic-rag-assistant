"""Answer synthesizer and answer verifier."""
import re

from pydantic import BaseModel

from app.agents.prompts import with_evidence
from app.core.errors import BudgetExceeded, ModelOutputError
from app.ingestion.chunk import split_sentences
from app.retrieval.nlp import content_tokens
from app.retrieval.search import term_coverage
from app.services.llm import TokenCallback
from app.services.run_context import RunContext

CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")
_ABSENCE = re.compile(r"\b(not (stated|found|specified|provided|mentioned|included|available|contain)|"
                      r"(does|do|did) not (state|say|specify|mention|provide|include|contain|give)|"
                      r"no (evidence|information|data|mention)|insufficient evidence|could not (find|be found))", re.I)


async def synthesize(ctx: RunContext, question: str, items: list[dict], not_found: list[str],
                     on_token: TokenCallback | None = None) -> tuple[str, bool]:
    """Write the cited answer. Returns (markdown, was_generated); falls back to quoting when out of budget."""
    gap = f"\n- These parts were not found, say so briefly in one sentence: {'; '.join(not_found)}" if not_found else ""
    task = (f"Answer this question using only the evidence: {question}\n"
            "- Start with the direct answer, naming the specific people, places or items involved. Be complete but "
            "concise, and do not repeat yourself.\n"
            "- End every sentence with the id of the evidence that states it, like [1] or [1][2].\n"
            "- Copy names, numbers and dates exactly. Do not calculate new figures.\n"
            "- Use a short bulleted list for several items, or a Markdown table for several database rows.\n"
            "- If sources disagree, report both and say that they disagree.\n"
            "- Do not write a list of sources, headings or closing remarks." + gap)
    try:
        text = await ctx.llm_text(with_evidence(items, task), 600, on_token=on_token)
        if text.strip():
            return drop_repeated_lines(text.strip()), True
    except BudgetExceeded:
        pass
    return extractive_answer(question, items), False


def drop_repeated_lines(text: str) -> str:
    """Remove sentences or bullets that a small model wrote twice. Blank lines and table rows stay."""
    seen: set[str] = set()
    kept = []
    for line in text.split("\n"):
        key = line.strip()
        if key and not key.startswith("|"):
            if key in seen:
                continue
            seen.add(key)
        kept.append(line)
    return "\n".join(kept).strip()


def extractive_answer(question: str, items: list[dict], limit: int = 4, only: set[int] | None = None) -> str:
    """Quote the best-matching evidence verbatim, as cited bullets. `only` restricts it to some evidence numbers."""
    terms = content_tokens(question)
    scored = []
    for number, item in enumerate(items, start=1):
        if only is not None and number not in only:
            continue
        if item["source_type"] == "database":
            rows = item["text"].split("\n")[2:]
            scored.append((1.0, number, "; ".join(rows[:6])))
            continue
        for sentence in split_sentences(item["text"]):
            score = term_coverage(terms, sentence)
            if score >= 0.4 and len(sentence) > 25:
                scored.append((score, number, sentence))
    best = sorted(scored, key=lambda s: -s[0])[:limit]
    return "\n".join(f"- {text} [{number}]" for _, number, text in best)


def cover_dropped_questions(answer: str, report: dict, tasks: list[dict], items: list[dict]) -> str:
    """Quote evidence for answered sub-questions that no surviving claim cites.

    The verifier can reject a true claim. A verbatim quote restores the fact without trusting the rejected wording.
    Sets `uncovered` to the number of sub-questions for which nothing could be quoted either.
    """
    numbers = {(e["source_ref"], e["text"][:200]): n for n, e in enumerate(items, start=1)}
    report["quoted"] = report["uncovered"] = 0
    if not report["removed"]:
        return answer
    for task in tasks:
        own = {numbers[k] for e in task["evidence"] if (k := (e["source_ref"], e["text"][:200])) in numbers}
        if task["status"] != "answered" or own & set(report["citations"]):
            continue
        quote = extractive_answer(task["question"], items, 1, own)
        if quote:
            answer += f"\n\nQuoted from the source, because the written claim did not pass verification:\n\n{quote}"
            report["citations"] = sorted({*report["citations"], *_cited(quote)})
            report["quoted"] += 1
        else:
            report["uncovered"] += 1
    return answer


class Claim(BaseModel):
    text: str
    citations: list[int]
    kind: str  # sentence | table | absence
    supported: bool | None = None
    reason: str = ""


def extract_claims(answer: str) -> list[Claim]:
    """Split an answer into checkable claims, each with its cited evidence numbers."""
    claims: list[Claim] = []
    table: list[str] = []

    def flush() -> None:
        if table:
            cited = sorted({n for r in table for n in _cited(r)}) or (claims[-1].citations if claims else [])
            claims.append(Claim(text="\n".join(table), citations=cited, kind="table"))
            table.clear()

    for line in answer.split("\n"):
        stripped = line.strip()
        if stripped.startswith("|"):
            table.append(stripped)
            continue
        flush()
        if not stripped or stripped.startswith("#") or set(stripped) <= {"-", "*", "_"}:
            continue
        # Keep a citation that follows the full stop with the sentence it belongs to.
        joined = re.sub(r"([.!?])\s*((?:\[\d+(?:\s*,\s*\d+)*\]\s*)+)", r" \2\1 ", stripped).strip()
        for sentence in split_sentences(joined):
            plain = CITATION.sub("", sentence).strip(" -*.:")
            if len(plain) < 3:
                continue
            kind = "absence" if _ABSENCE.search(plain) else "sentence"
            claims.append(Claim(text=sentence, citations=_cited(sentence), kind=kind))
    flush()
    return claims


def _cited(text: str) -> list[int]:
    return sorted({int(n) for group in CITATION.findall(text) for n in group.split(",")})


def _numbers(text: str) -> set[str]:
    out = set()
    for raw in _NUMBER.findall(text):
        value = raw.replace(",", "").rstrip(".")
        try:
            out.add(f"{float(value):g}" if len(value) < 12 else value)
        except ValueError:
            continue
    return out


def unsupported_numbers(claim: str, sources: str) -> set[str]:
    """Figures in the claim that appear in none of the source texts."""
    text = re.sub(r"^\s*(\d+\.|[-*])\s+", "", CITATION.sub("", claim))
    text = re.sub(r"(\d{4})-(\d{2})-(\d{2})", r"\1 \2 \3", text)
    sources = re.sub(r"(\d{4})-(\d{2})-(\d{2})", r"\1 \2 \3", sources)
    return _numbers(text) - _numbers(sources)


class Verdict(BaseModel):
    claim: int
    evidence: list[int]
    supported: bool


class Verdicts(BaseModel):
    verdicts: list[Verdict]
    contradiction: str


async def verify(ctx: RunContext, question: str, answer: str, items: list[dict]) -> tuple[str, dict]:
    """Check every claim against the evidence, correct wrong citations, and remove claims nothing supports.

    The model names the evidence that states each claim. Code then checks that this evidence exists and holds every
    figure in the claim. Returns the cleaned answer and a verification report.
    """
    claims = extract_claims(answer)
    unknown = sorted({n for c in claims for n in c.citations if not 1 <= n <= len(items)})
    everything = _cited_text(question, items, list(range(1, len(items) + 1)))
    checked = [c for c in claims if c.kind != "absence"]
    for claim in checked:
        claim.citations = [n for n in claim.citations if 1 <= n <= len(items)]
        if extra := unsupported_numbers(claim.text, everything):
            claim.supported, claim.reason = False, f"Figure not in any source: {', '.join(sorted(extra))}"
        elif claim.kind == "table":
            _settle(claim, claim.citations, question, items)

    pending = [c for c in checked if c.supported is None]
    contradiction, method = "", "rules and model"
    if pending:
        listed = "\n".join(f"{i}. {CITATION.sub('', c.text).strip()} (cites {', '.join(map(str, c.citations)) or 'nothing'})"
                           for i, c in enumerate(pending, start=1))
        try:
            result = await ctx.llm_json(with_evidence(items, (
                f"Check each claim against the evidence.\nClaims:\n{listed}\n"
                "- verdicts: one entry per claim number. evidence lists the ids of the evidence that states the claim. "
                "The cited id can be wrong, so correct it. Use [] if none states it. supported is true if that evidence "
                "states the claim or it follows directly, and false if the claim adds or changes facts.\n"
                "- contradiction: if two pieces of evidence contradict each other on the question, say how in at most "
                "25 words. Otherwise an empty string.")), Verdicts, 60 + 35 * len(pending))
            verdicts = {v.claim: v for v in result.verdicts}
            contradiction = result.contradiction.strip()
            if contradiction.lower().rstrip(".") in ("none", "no", "n/a", "no contradiction"):
                contradiction = ""
            for i, c in enumerate(pending, start=1):
                verdict = verdicts.get(i)
                stated_by = sorted({n for n in verdict.evidence if 1 <= n <= len(items)}) if verdict else []
                if verdict and verdict.supported and stated_by:
                    # Keep the writer's citations when the verifier agrees with at least one of them.
                    agreed = [n for n in c.citations if n in stated_by]
                    _settle(c, agreed or stated_by, question, items)
                else:
                    c.supported, c.reason = False, "The evidence does not state this"
        except (BudgetExceeded, ModelOutputError):
            method = "rules only"
            for c in pending:
                best = _attribute(c.text, items)
                _settle(c, c.citations or ([best] if best else []), question, items)
                source = _cited_text("", items, c.citations)
                if c.supported and term_coverage(content_tokens(CITATION.sub("", c.text)), source) < 0.6:
                    c.supported, c.reason = False, "Too little overlap with the cited evidence"

    kept = [c for c in checked if c.supported]
    cleaned = _rebuild(answer, claims) if len(kept) < len(checked) or unknown or any(c.reason for c in kept) else answer
    return cleaned, {
        "verified": bool(kept) and not contradiction,
        "method": method,
        "claims_checked": len(checked),
        "claims_supported": len(kept),
        "removed": [{"text": CITATION.sub("", c.text).strip(), "reason": c.reason} for c in checked if not c.supported],
        "unknown_citations": unknown,
        "citations": sorted({n for c in kept for n in c.citations}),
        "contradiction": contradiction,
    }


def _cited_text(question: str, items: list[dict], cited: list[int]) -> str:
    return " ".join([question] + [f"{items[n - 1]['text']} {items[n - 1]['source_name']}" for n in cited])


def _settle(claim: Claim, citations: list[int], question: str, items: list[dict]) -> None:
    """Accept a claim with these citations if they hold all of its figures, adding one more source if that helps."""
    if missing := unsupported_numbers(claim.text, _cited_text(question, items, citations)):
        match = _attribute(claim.text, items, missing, 0.0)
        if match:
            citations = sorted({*citations, match})
            missing = unsupported_numbers(claim.text, _cited_text(question, items, citations))
    if missing or not citations:
        claim.supported = False
        claim.reason = f"Figure not in the cited source: {', '.join(sorted(missing))}" if missing else "No valid citation"
        return
    claim.supported = True
    claim.reason = "" if citations == claim.citations else "Citation corrected"
    claim.citations = citations


def _attribute(text: str, items: list[dict], figures: set[str] | None = None, threshold: float = 0.7) -> int | None:
    """Number of the evidence a sentence came from, if one clearly contains it.

    The evidence must hold `figures`, or every figure in the sentence when none are given.
    """
    terms = content_tokens(CITATION.sub("", text))
    scores = []
    for item in items:
        missing = figures - _numbers(item["text"]) if figures else unsupported_numbers(text, item["text"])
        scores.append(-1 if missing else term_coverage(terms, item["text"]))
    best = max(range(len(items)), key=lambda i: scores[i], default=None)
    return best + 1 if best is not None and scores[best] >= threshold else None


def _rebuild(answer: str, claims: list[Claim]) -> str:
    """Re-render the answer from surviving claims, keeping its bullets, tables and paragraphs."""
    remaining = list(claims)
    out: list[str] = []
    in_table = False
    for line in answer.split("\n"):
        stripped = line.strip()
        if stripped.startswith("|"):
            if not in_table:
                in_table = True
                table = next((c for c in remaining if c.kind == "table"), None)
                if table:
                    remaining.remove(table)
                    if table.supported:
                        out += ["", *table.text.split("\n"), ""]
            continue
        in_table = False
        if not stripped or stripped.startswith("#"):
            out.append(line)
            continue
        bullet = re.match(r"^(\s*(?:[-*]|\d+\.)\s+)", line)
        sentences: list[str] = []
        joined = re.sub(r"([.!?])\s*((?:\[\d+(?:\s*,\s*\d+)*\]\s*)+)", r" \2\1 ", stripped).strip()
        while remaining and remaining[0].kind != "table" and remaining[0].text in joined:
            claim = remaining.pop(0)
            joined = joined.replace(claim.text, "", 1)
            if claim.kind == "absence":
                sentences.append(CITATION.sub("", claim.text).replace(" .", "."))
            elif claim.supported:
                body = CITATION.sub("", claim.text).rstrip(" .!?")
                body = re.sub(r"\s+([,;:])", r"\1", re.sub(r"\s{2,}", " ", body))
                sentences.append(f"{body}. " + "".join(f"[{n}]" for n in claim.citations))
        if sentences:
            text = " ".join(sentences)
            out.append(text if not bullet or text.lstrip().startswith(bullet.group(1).strip()) else bullet.group(1) + text)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
