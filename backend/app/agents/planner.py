"""Question classifier, research planner and query decomposer."""
import re
from typing import Literal

from pydantic import BaseModel, Field, create_model

from app.agents.prompts import clean_evidence, messages
from app.ingestion.chunk import split_sentences
from app.retrieval.nlp import content_tokens
from app.retrieval.search import term_coverage
from app.services.run_context import RunContext


class SubQuestion(BaseModel):
    question: str
    expected_evidence: str = ""
    source: str
    depends_on: list[int] = Field(default_factory=list)


_SECOND_QUESTION = re.compile(r"[,;]?\s+and\s+(?:in |at |by |for |to )?(who|whom|whose|what|when|where|why|which|how)\b",
                              re.I)


_DESCRIBED = re.compile(r"\bthe\s+(?:[\w-]+\s+){1,4}?(?:that|which|with|who)\s.*?"
                        r"\b(?:most|least|fewest|highest|lowest|largest|smallest|biggest|best|worst)\b", re.I)


def needs_steps(question: str) -> bool:
    """True when the wording itself shows two lookups. Small models often classify these as one.

    Either a second question follows ("Which region ..., and who ...?"), or the subject must be found first ("Who
    manages the region with the most ...?").
    """
    second = _SECOND_QUESTION.search(question)
    # "and how many" usually asks for the number behind the same ranking, which one query returns.
    if second and not re.match(r"\s*(many|much)\b", question[second.end():], re.I):
        return True
    return bool(_DESCRIBED.search(question))


def _source_type(available: list[str]):
    return Literal[tuple(available)]  # type: ignore[valid-type]


def focus(text: str, question: str, limit: int = 220) -> str:
    """The sentences of a passage that best match the question."""
    terms = content_tokens(question)
    sentences = split_sentences(clean_evidence(text, 2000))
    best = sorted(range(len(sentences)), key=lambda i: -term_coverage(terms, sentences[i]))[:2]
    return " ".join(sentences[i] for i in sorted(best))[:limit]


def source_catalog(catalog: dict, preview: list[dict] | None = None) -> str:
    """Describe what each enabled source holds, so routing is based on real contents.

    `preview` holds the passages closest to the question. Showing them lets the model see whether the files
    cover the topic instead of guessing from filenames.
    """
    lines = []
    if "documents" in catalog:
        lines.append("- documents: text search over uploaded files, for policies, explanations, reports, people and "
                     "plans: " + ", ".join(catalog["documents"][:30]))
        for p in preview or []:
            lines.append(f"    closest passage, {p['source_name']}: \"{p['text']}\"")
    if "database" in catalog:
        lines.append("- database: SQL over tables, for filtering, counting, sums, averages, rankings or looking up "
                     "records: " + "; ".join(catalog["database"][:12]))
    if "web" in catalog:
        lines.append("- web: public internet search, for current events or facts the files would not contain")
    return "\n".join(lines)


async def classify(ctx: RunContext, question: str, catalog: dict, history: list[dict],
                   preview: list[dict] | None = None) -> BaseModel:
    """Decide between direct retrieval and multi-step research, and pick a source for the direct case."""
    # Field names are in alphabetical order on purpose: Ollama generates keys alphabetically, and the model should
    # reason before it decides.
    fields: dict = {"analysis": (str, ...), "multi_hop": (bool, ...), "source": (_source_type(list(catalog)), ...)}
    context = ""
    if history:
        fields = fields | {"full_question": (str, ...)}
        turns = "\n".join(f"{m['role']}: {m['content'][:500]}" for m in history[-4:])
        context = (f"Conversation so far:\n{turns}\n\nRewrite the new question as full_question, "
                   "replacing references like 'it' or 'that one' with what they refer to. ")
    schema = create_model("Classification", **fields)
    prompt = (f"{context}Sources available:\n{source_catalog(catalog, preview)}\n\nNew question: {question}\n\n"
              "TASK: Classify the question.\n"
              "- analysis: at most 20 words on which facts must be looked up, and where.\n"
              "- multi_hop: true only if it needs two or more separate lookups, such as facts about different topics, "
              "a comparison of things described in different places, or one answer needed to ask for the next. "
              "One SQL query, even with grouping or a join, is a single lookup.\n"
              "- source: the single best source to start with. Prefer documents if a closest passage covers the topic, "
              "and database if the answer is a record, count, total, average or ranking from a table.")
    return await ctx.llm_json(messages(prompt), schema, 160)


async def plan(ctx: RunContext, question: str, catalog: dict,
               preview: list[dict] | None = None) -> list[SubQuestion]:
    """Break a complex question into sub-questions with sources and dependencies."""
    limit = ctx.limits.max_sub_questions
    item = create_model("PlannedQuestion", expected=(str, ...), question=(str, ...),
                        source=(_source_type(list(catalog)), ...), uses_answers_of=(list[int], ...))
    schema = create_model("ResearchPlan", sub_questions=(list[item], Field(min_length=1, max_length=limit)))
    prompt = (f"Sources available:\n{source_catalog(catalog, preview)}\n\nQuestion: {question}\n\n"
              f"TASK: Split the question into the fewest sub-questions that fully cover it (at most {limit}).\n"
              "- expected: at most 10 words on what evidence would answer it.\n"
              "- question: one self-contained lookup that names its subject. Do not add topics that were not asked.\n"
              "- source: the best source for that sub-question.\n"
              "- uses_answers_of: numbers (starting at 1) of earlier sub-questions whose answer is needed first, else [].\n"
              "Do not add a final sub-question that only combines or compares the others.")
    result = await ctx.llm_json(messages(prompt), schema, 120 * limit)
    return [SubQuestion(question=s.question, expected_evidence=s.expected, source=s.source,
                        depends_on=s.uses_answers_of) for s in result.sub_questions]


def decompose(question: str, planned: list[SubQuestion], limit: int, available: list[str]) -> list[dict]:
    """Turn a plan into executable tasks: drop blanks and duplicates, enforce the limit, fix dependencies."""
    tasks: list[dict] = []
    position: dict[int, int] = {}
    seen: dict[str, int] = {}
    for number, sub in enumerate(planned, start=1):
        text = " ".join(sub.question.split())
        key = text.lower().rstrip("?. ")
        if not key:
            continue
        if key in seen:
            position[number] = seen[key]
            continue
        if len(tasks) >= limit:
            break
        position[number] = seen[key] = len(tasks)
        # Only earlier tasks can be dependencies, which also rules out cycles.
        depends = sorted({position[d] for d in sub.depends_on if d in position and position[d] < len(tasks)})
        tasks.append(new_task(len(tasks), text, sub.source if sub.source in available else available[0],
                              sub.expected_evidence, depends))
    return tasks or [new_task(0, question, available[0])]


def new_task(index: int, question: str, source: str, expected: str = "", depends_on: list[int] | None = None) -> dict:
    return {"index": index, "question": question, "query": question, "source": source, "expected_evidence": expected,
            "depends_on": depends_on or [], "status": "pending", "retries": 0, "grade": {}, "finding": "",
            "tried": [], "evidence": []}


class ResolvedQuestion(BaseModel):
    question: str


async def resolve_dependencies(ctx: RunContext, task: dict, findings: list[tuple[str, str]]) -> str:
    """Fill answers from earlier sub-questions into a dependent one."""
    known = "\n".join(f"- {q} -> {a}" for q, a in findings)
    prompt = (f"Already established:\n{known}\n\nNext question: {task['question']}\n\n"
              "TASK: The next question points to something by description. Replace the whole description with the "
              "established name. The new question must be shorter and must contain the name. Do not answer it.\n"
              "Example: with 'Which river is longest? -> The Nile is 6,650 km long', the question 'Which countries does "
              "the longest river cross?' becomes 'Which countries does the Nile cross?'")
    resolved = (await ctx.llm_json(messages(prompt), ResolvedQuestion, 120)).question.strip() or task["question"]
    # A small model sometimes returns the question unchanged. Without the earlier answer the search would go astray.
    new_words = set(content_tokens(known)) - set(content_tokens(" ".join([task["question"], *(q for q, _ in findings)])))
    if new_words and not new_words & set(content_tokens(resolved)):
        return with_findings(task["question"], findings)
    return resolved


def with_findings(question: str, findings: list[tuple[str, str]]) -> str:
    return f"{question} (known: {'; '.join(a for _, a in findings)})"
