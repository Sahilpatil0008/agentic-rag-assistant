"""Answers a question without a large language model: split, search, read, check.

The answer is made of sentences quoted from the files and of values returned by a query, so it cannot contain anything
that is not in a source. It takes seconds on two processor cores. The price is that it does not write text of its own:
it cannot compare, explain or reason beyond what a sentence or a table states.
"""
import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from string import ascii_lowercase

from sqlalchemy import select

from app.agents.grader import source_reliability
from app.core.errors import ToolError
from app.database.models import Document, DocumentChunk
from app.database.session import SessionLocal
from app.fast import current, documents, tables
from app.fast.questions import PRIVATE, Lookup, fill, follow_up, plain, split
from app.retrieval.nlp import content_tokens, stem
from app.retrieval.search import term_coverage
from app.services.llm import ollama as models
from app.services.run_context import RunContext
from app.tools.database_query import load_datasets
from app.tools.document_search import document_search
from app.tools.web_search import published_day, web_search

LABEL = {"documents": "document search", "database": "database query", "web": "web search"}
NODE = {"documents": "document_retriever", "database": "database_retriever", "web": "web_retriever"}
# Reader score that counts as an answer. On the sample files, answerable questions score above 0 and others below.
MIN_SCORE = -0.2
_SUBJECT = re.compile(r"\b(?:for|of|about|to|from)\s+(?:the\s+|an?\s+|our\s+)?([\w-]+(?:\s+[\w-]+){0,2})\s*\??$", re.I)
NOT_FOUND = "The selected sources do not contain an answer to this question."


@dataclass
class Found:
    """What one search gave: the evidence, and the answer if there is one."""
    items: list[dict] = field(default_factory=list)
    best: dict | None = None
    short: str = ""
    sentences: list[str] = field(default_factory=list)
    confidence: float = 0.0
    missing: str = "No passage states the answer."


def _mark(text: str, start: int, end: int) -> tuple[str, str]:
    """The whole sentence around an answer with the answer in bold, and the answer alone."""
    breaks = [m.end() for m in re.finditer(r"[.!?]\s+(?=[A-Z0-9\"'(])|\n", text[:start])]
    left = max(breaks, default=0)
    ending = re.search(r"[.!?](?=\s|$)|\n(?=[A-Z0-9•-])", text[end:])
    right = end + ending.end() if ending else len(text)
    while end > start and text[end - 1] in " .,;:\n":
        end -= 1
    before, short, after = text[left:start], text[start:end], text[end:right]
    sentence = " ".join(f"{before}**{' '.join(short.split())}**{after}".split())
    if len(sentence) > 420:
        sentence = f"**{' '.join(short.split())}**"
    return sentence, " ".join(short.split())


def _other_subject(question: str, item: dict) -> bool:
    """True for a passage that never mentions what the question is about, such as groceries in "return period for
    groceries". The reader would otherwise answer with the period of another product."""
    subject = _SUBJECT.search(question)
    wanted = set(content_tokens(subject[1])[-1:]) if subject else set()
    present = set(content_tokens(f"{item['source_name'].replace('_', ' ')} {item['text']}"))
    # Names, seen by their capital letter, must be there too: "Who works in Pune?" needs a passage about Pune.
    names = {t for name in re.findall(r"(?<=[a-z,] )[A-Z][A-Za-z]{2,}", question) for t in content_tokens(name)}
    return bool(wanted) and not wanted & present or len(names - present) > len(names & present)


def _edits(word: str) -> set[str]:
    """Every string that is one typing mistake away."""
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    return {a + b[1:] for a, b in splits if b} | {a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1} \
        | {a + c + b[1:] for a, b in splits if b for c in ascii_lowercase} \
        | {a + c + b for a, b in splits for c in ascii_lowercase}


async def _correct_spelling(question: str, datasets: list[dict], document_ids: list[str] | None) -> str:
    """Correct words that are one typing mistake away from a real one. A reader takes "furnitur" for something else."""
    # Names such as India are only known with a capital letter, but many people type them without.
    suspects = [w for w in re.findall(r"\b[A-Za-z]{3,}\b", question)
                if not w.isupper() and not models.word_rank(w) and not models.word_rank(w.capitalize())]
    if not suspects:
        return question
    query = select(DocumentChunk.text).limit(1000)
    if document_ids is not None:
        query = query.where(DocumentChunk.document_id.in_(document_ids))
    async with SessionLocal() as db:
        texts = list(await db.scalars(query))
        names = select(Document.filename).where(Document.status == "indexed")
        texts += list(await db.scalars(names.where(Document.id.in_(document_ids)) if document_ids else names))
    texts += [f"{d['table']} {' '.join(c['name'] for c in d['columns'])}".replace("_", " ") for d in datasets]
    in_files = set(re.findall(r"[a-z]+", " ".join(texts).lower().replace("_", " ")))
    stems = {stem(w) for w in in_files}
    for word in (w for w in suspects if w.lower() not in in_files | tables.QUESTION_WORDS):
        # A short word that nothing knows is more likely a name than a mistake.
        options = [w for w in _edits(word.lower()) if w in in_files or len(word) > 5 and models.word_rank(w)]
        if options:
            # Prefer words from the files, then common words.
            better = min(options, key=lambda w: (w not in in_files, stem(w) not in stems, models.word_rank(w) or 10**6))
            question = re.sub(rf"\b{word}\b", better, question)
    return question


async def _periods_missing(question: str, item: dict) -> str:
    """A year or quarter that the source never mentions means the passage is about another period."""
    asked = set(re.findall(r"\b(?:19|20)\d\d\b|\bq[1-4]\b", question.lower()))
    text = f"{item['source_name']} {item['text']} {item['meta'].get('published') or ''}".lower().replace("_", " ")
    missing = {p for p in asked if not re.search(rf"\b{p}\b", text)}
    if missing and item["source_type"] == "document":
        async with SessionLocal() as db:
            whole = " ".join(await db.scalars(select(DocumentChunk.text).where(
                DocumentChunk.document_id == item["source_ref"]))).lower()
        missing = {p for p in missing if not re.search(rf"\b{p}\b", whole)}
    return ", ".join(sorted(missing)).upper()


async def _read(ctx: RunContext, question: str, items: list[dict]) -> Found:
    """Let the reader look for the answer in every passage, and keep the best one."""
    found, best_rank = Found(items), -math.inf
    asked = plain(question)
    for item in items:
        ctx.usage.llm_calls += 1
        span = await models.read(asked, item["text"])
        if period := await _periods_missing(question, item):
            found.missing = f"Nothing in the sources is about {period}."
            continue
        coverage = term_coverage(content_tokens(asked), f"{item['source_name']} {item['text']}")
        rank = span.score + 3 * item["retrieval_score"] + 3 * coverage
        if span.score >= MIN_SCORE and rank > best_rank and not _other_subject(asked, item):
            sentence, short = _mark(item["text"], span.start, span.end)
            best_rank = rank
            found.best, found.short, found.sentences = item, short, [sentence]
            found.confidence = 1 / (1 + math.exp(-(span.score + 1) / 2))
    return found


def _quoted(statements: list[tuple[str, dict]], short: str) -> Found:
    """An answer of several statements, each with the evidence it comes from."""
    items: list[dict] = []
    sentences = []
    for text, item in statements:
        known = next((n for n, e in enumerate(items) if e["text"] == item["text"]), None)
        if known is None:
            known = len(items)
            items.append(item)
        sentences.append(f"{text} \x00{known}")  # which passage it came from
    return Found(items, items[0], short, sentences, 0.9) if items else Found()


async def _explain_topic(question: str, state: dict, top_k: int) -> Found:
    """The sentences closest to what should be explained, from passages that mention it."""
    items = await document_search(plain(question), top_k, state.get("document_ids"))
    topic = set(content_tokens(question)) - documents.FILLER
    near = [i for i in items if i["retrieval_score"] >= 0.3
            and len(topic & set(content_tokens(f"{i['source_name']} {i['text']}"))) >= max(1, len(topic) / 2)]
    owner = {s: item for item in near for s in documents.prose(item["text"])}
    if not owner or not topic:
        return Found(items)
    texts = list(owner)[:60]
    picked = await documents.central_sentences(texts, 4, question)
    return _quoted([(texts[n], owner[texts[n]]) for n in picked], " ".join(sorted(topic)))


async def _whole(request: documents.Request, question: str, datasets: list[dict], state: dict, top_k: int) -> Found:
    if request.kind == "topic":
        return await _explain_topic(question, state, top_k)
    if request.kind == "missing":
        return Found(missing="No file has a section about this.")
    if request.kind == "file":
        return _quoted(await documents.overview(request.file, datasets), request.file.name)
    return _quoted([(line, file.item(section)) for file, section in request.sections
                    for line in documents.section_lines(section)], request.sections[0][1].title)


async def _from_web(ctx: RunContext, question: str, state: dict) -> Found:
    """Search the internet. A question about one day only accepts results that are about that day."""
    day = state.get("day")
    explain = documents.EXPLAIN.search(question) or current.HEADLINES.search(question)
    news = bool(day or current.NEWS.search(question))
    items, _ = await web_search(current.query(question), 20 if news else ctx.limits.top_k, news=news, day=day)
    if day:
        near = {day, day + timedelta(days=1)}
        items = [i for i in items if current.mentions(f"{i['source_name']} {i['text']} {i['meta']['snippet']}", day)
                 or published_day(i["meta"]["published"]) in near]
        if not items:
            return Found(missing=f"The search found nothing about {current.written(day)}.")
    topic = current.subject(question, day)
    if news:  # "India vs Australia" must not be answered with another match of the same day
        items = [i for i in items if current.is_about(topic, f"{i['source_name']} {i['text']}")]
    found = Found(items[:ctx.limits.top_k]) if explain else await _read(ctx, question, items[:ctx.limits.top_k])
    if found.best or not (explain or news):
        return found
    # The sentences or headlines closest to the subject. Those that say how something ended come first.
    owner: dict[str, dict] = {}
    for item in items:
        if current.is_about(topic, f"{item['source_name']} {item['text']}"):
            headline = item["meta"]["provider"].endswith("News") and item["meta"]["snippet"] == item["text"]
            lines = [item["text"]] if headline else documents.prose(item["text"])
            for text in lines or [" ".join(item["text"].split()[:45])]:
                if "?" not in text:
                    owner.setdefault(text, item)
    if news and current.ASKS_RESULT.search(question):
        owner = {text: item for text, item in owner.items() if current.RESULT.search(text)}
    if not owner:
        return found
    texts = list(owner)[:80]
    vectors = await models.embed(texts)
    wanted = (await models.embed([current.query(question)], query=True))[0]

    def value(n: int) -> float:
        if not news:
            return float(vectors[n] @ wanted)
        reported = 0.1 if owner[texts[n]]["meta"]["published"] else 0
        return float(vectors[n] @ wanted) + reported + 0.15 * bool(current.RESULT.search(texts[n]))
    score = {n: value(n) for n in range(len(texts))}
    if any(not current.FILLER.search(t) for t in texts):
        score = {n: s for n, s in score.items() if not (news and current.FILLER.search(texts[n]))}
    picked: list[int] = []
    for n in sorted(score, key=lambda n: -score[n]):
        if len(picked) < 4 and all(float(vectors[n] @ vectors[m]) < 0.9 for m in picked):
            picked.append(n)
    return _quoted([(texts[n], owner[texts[n]]) for n in picked], current.query(question))


async def _search(ctx: RunContext, source: str, question: str, context: str, state: dict, prepared) -> Found:
    if source == "database":
        if not prepared:
            return Found(missing="No table has these columns and values.")
        item, short, sentences = prepared
        return Found([item], item, short, sentences, item["retrieval_score"])
    if source == "web":
        return await _from_web(ctx, question, state)
    else:
        items = await document_search(plain(question), ctx.limits.top_k, state.get("document_ids"))
    return await _read(ctx, question, items)


def _grade(question: str, found: Found) -> dict:
    """The same measured signals as the full engine, with the reader's score in place of the model's judgement."""
    items = found.items
    relevance = max((i["retrieval_score"] for i in items), default=0.0)
    is_table = bool(items) and items[0]["source_type"] == "database"
    text = " ".join(f"{i['source_name']} {i['text']}" for i in items)
    coverage = 1.0 if is_table else term_coverage(content_tokens(question), text)
    reliability = max((source_reliability(i) for i in items), default=0.0)
    signals = 0.45 * relevance + 0.30 * coverage + 0.25 * reliability
    score = 0.5 * signals + 0.5 * found.confidence if found.best else 0.5 * signals
    return {"evidence_score": round(score, 3), "relevance_score": round(relevance, 3),
            "coverage_score": round(coverage, 3), "reliability_score": round(reliability, 3),
            "sufficient": found.best is not None, "finding": found.short,
            "missing_information": "" if found.best else found.missing,
            "explanation": f"relevance {relevance:.2f}, term coverage {coverage:.2f}, "
                           f"source reliability {reliability:.2f}"}


def _supported(sentence: str, item: dict) -> bool:
    """Check a sentence against its source: quotes must be there word for word, table values must be in the result."""
    if item["source_type"] == "database":
        values = {tables.show(v) for r in item["meta"]["rows"] for v in r}
        return all(part in values or all(p in values for p in part.split(" and "))
                   for part in re.findall(r"\*\*(.+?)%?\*\*", sentence))
    text = " ".join(item["text"].split())
    parts = re.split(r"\*\*: | · ", sentence) if "section" in item["meta"] else [sentence]
    return all(" ".join(part.replace("**", "").split()) in text for part in parts)


async def run_fast(ctx: RunContext, state: dict) -> dict:
    """Answer a question. Takes and returns the same fields as the workflow."""
    enabled = [s for s in ("documents", "database", "web") if s in state["catalog"]]
    datasets = await load_datasets(state.get("datasets")) if "database" in enabled else []
    async with ctx.step("classifier", "Reading the question") as step:
        question = await _correct_spelling(state["question"], datasets, state.get("document_ids"))
        question = follow_up(question, state.get("history") or [])
        day = None
        if "web" in enabled and not PRIVATE.search(question):
            question, day = current.with_date(question, datetime.now(UTC).date())
        state = state | {"day": day}
        files = await documents.load(state.get("document_ids")) if "documents" in enabled else []
        whole = documents.understand(question, files)
        lookups = [Lookup(question)] if whole else split(question, ctx.limits.max_sub_questions)
        step.update(f"Question has {len(lookups)} part{'s' if len(lookups) > 1 else ''}",
                    detail="" if question == state["question"] else f"Understood as: {question}")
    tasks = [{"index": n, "question": part.question.replace("{}", f"that {part.noun}"), "query": "",
              "expected_evidence": "", "source": part.hint if part.hint in enabled else enabled[0],
              "depends_on": part.depends_on, "status": "pending", "retries": 0, "grade": {}}
             for n, part in enumerate(lookups)]
    if len(tasks) > 1:
        async with ctx.step("planner", "Planning the research") as step:
            step.update(f"Research plan with {len(tasks)} steps", detail=" | ".join(t["question"] for t in tasks),
                        tasks=[{k: t[k] for k in ("index", "question", "source", "depends_on")} for t in tasks])

    results: list[Found] = []
    stopped = ""
    unreachable = False
    for lookup, task in zip(lookups, tasks, strict=True):
        i = task["index"]
        found, tried = Found(), []
        if lookup.depends_on and lookup.noun:
            # "that region" is the region found earlier, even when another question came in between.
            named = re.compile(rf"(?:which|what)\b.{{0,30}}\b{re.escape(lookup.noun.split()[-1])}\b", re.I)
            asked = [n for n in range(i) if named.match(tasks[n]["question"])]
            lookup.depends_on = task["depends_on"] = asked[-1:] or lookup.depends_on
        before = results[lookup.depends_on[0]] if lookup.depends_on else None
        if before and not before.best:
            task["status"], task["grade"] = "skipped", {"missing_information": "It needs an answer that was not found."}
            results.append(found)
            continue
        context = f"{tasks[lookup.depends_on[0]]['question']} {before.short}" if before else ""
        async with ctx.step("router", "Choosing a source", task=i) as step:
            if before:
                task["question"] = fill(lookup, before.short)
            prepared = await tables.answer(task["question"], datasets, context) if datasets else None
            request = None if prepared else documents.understand(task["question"], files)
            order = [s for s in (lookup.hint, "database" if prepared else "documents", "documents", "web")
                     if s in enabled]
            # A question about "our" files is not sent to the internet unless it asks for that.
            private = PRIVATE.search(task["question"]) or documents.about_person(task["question"], files)
            if private and lookup.hint != "web" and len(enabled) > 1:
                order = [s for s in order if s != "web"]
            if request and request.kind != "topic":
                order = ["documents"]  # it is about a file here, so the internet cannot help
            elif "web" in order and not prepared and (day or current.NEWS.search(task["question"])):
                order.insert(0, "web")
            order = list(dict.fromkeys(order)) or enabled[:1]
            task["source"], task["query"] = order[0], task["question"]
            step.update(f"Selected {LABEL[order[0]]}", source=order[0], query=task["question"])
        for source in order[:1 + ctx.limits.max_retries]:
            if stopped := ctx.stop_reason():
                break
            task["retries"], task["source"] = len(tried), source
            async with ctx.step(NODE[source], f"Running a {LABEL[source]}", task=i, query=task["question"],
                                source=source, retry_count=len(tried)) as step:
                ctx.count_retrieval()
                try:
                    if request and source == "documents":
                        found = await _whole(request, task["question"], datasets, state, ctx.limits.top_k)
                    if not found.best and not (request and request.kind == "missing"):
                        found = await _search(ctx, source, task["question"], context, state, prepared)
                    names = ", ".join(dict.fromkeys(e["source_name"] for e in found.items))
                    count = len(found.items)
                    step.update(f"{count} result{'s' if count != 1 else ''} from {LABEL[source]}", evidence_count=count,
                                detail=found.items[0]["source_ref"] if source == "database" and count else
                                f"From {names}" if names else "Nothing matched")
                except ToolError as exc:
                    found = Found(missing=str(exc))
                    unreachable = unreachable or source == "web"
                    step.update("The search failed", status="error", detail=str(exc), evidence_count=0)
            tried.append(found)
            async with ctx.step("grader", "Grading evidence", task=i, source=source,
                                retry_count=len(tried) - 1) as step:
                task["grade"] = _grade(task["question"], found)
                step.update("Evidence sufficient" if found.best else "Evidence does not answer the question",
                            status="success" if found.best else "warning", grade=task["grade"]["evidence_score"],
                            detail=task["grade"]["explanation"] if found.best else found.missing)
            if found.best:
                break
        task["status"] = "answered" if found.best else "insufficient"
        results.append(found)
        if stopped:
            break
    for task in tasks[len(results):]:
        task["status"], task["grade"] = "skipped", {"missing_information": stopped}
        results.append(Found())

    # Number the evidence: what the answer uses first, then what was read but not used.
    evidence: list[dict] = []
    numbers: dict[tuple, int] = {}

    def add(item: dict, task: int, grade: float) -> int:
        key = (item["source_ref"], item["text"][:200])
        if key not in numbers:
            numbers[key] = len(evidence) + 1
            evidence.append({k: v for k, v in item.items() if k != "empty"} | {
                "id": str(uuid.uuid4()), "number": numbers[key], "task": task, "evidence_grade": grade,
                "retrieved_at": datetime.now(UTC).isoformat()})
        return numbers[key]

    async with ctx.step("generator", "Putting the answer together") as step:
        claims: list[tuple[str, int]] = []
        for n, found in enumerate(results):
            for sentence in found.sentences:
                text, _, passage = sentence.partition(" \x00")
                item = found.items[int(passage)] if passage else found.best
                claims.append((text, add(item, n, tasks[n]["grade"]["evidence_score"])))
        for n, found in enumerate(results):
            for item in found.items[:3]:
                add(item, n, round(0.5 * item["retrieval_score"], 3))
        step.update("Answer put together", evidence_count=len(evidence),
                    detail="Sentences are quoted from the sources, and numbers come from the query result")
    async with ctx.step("verifier", "Checking the answer against its sources") as step:
        kept = [(text, n) for text, n in claims if _supported(text, evidence[n - 1])]
        removed = [{"text": t, "reason": "not found in the cited source"} for t, n in claims if (t, n) not in kept]
        step.update(f"{len(kept)} of {len(claims)} statements found in their source",
                    status="success" if claims and not removed else "warning")
    kept = list(dict.fromkeys(kept))
    open_questions = [t["question"] for t in tasks if t["status"] != "answered"]
    lines = [f"{text} [{n}]" for text, n in kept]
    answer = lines[0] if len(lines) == 1 else "\n".join(f"- {line}" for line in lines)
    if not kept:
        answer = NOT_FOUND
        if unreachable:
            answer += " The web search did not respond, so it may be worth asking again in a few minutes."
        elif "web" not in enabled and any(p.search(question) for p in (current.NEWS, current.RELATIVE)):
            answer += " Turn on Web to look on the internet as well."
    elif open_questions:
        answer += "\n\nNot found in the sources: " + " ".join(open_questions)
    return {"answer": answer, "evidence": evidence, "rejected": [], "tasks": tasks, "stopped": stopped,
            "plan": {"tasks": [{k: t[k] for k in ("index", "question", "source", "depends_on")} for t in tasks]},
            "status": "insufficient" if not kept else "partial" if open_questions else "completed",
            "verification": {"claims_checked": len(claims), "claims_supported": len(kept), "removed": removed,
                             "citations": sorted({n for _, n in kept}), "sub_questions": len(tasks),
                             "sub_questions_answered": len(tasks) - len(open_questions)}}
