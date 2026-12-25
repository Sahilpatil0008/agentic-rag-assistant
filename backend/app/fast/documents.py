"""Questions about a whole file or one of its sections: "explain my resume", "what are the projects", "list the skills".

These have no one-sentence answer for the reader to find. The structure of the file answers them instead: its headings,
the lines under each heading, and for tables what a few queries return. Every line shown is quoted.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from sqlalchemy import select

from app.core.errors import ToolError
from app.database.models import Document, DocumentChunk
from app.database.session import SessionLocal
from app.fast import tables
from app.ingestion.chunk import split_sentences
from app.retrieval.nlp import STOPWORDS, stem
from app.services.llm import ollama as models
from app.tools.database_query import run_sql

# Words for the same section. Question words and headings are both mapped to the first word of a group.
_SAME = [("project",), ("skill", "technology", "tech", "stack", "tool", "competency", "expertise", "proficiency"),
         ("experience", "employment", "internship", "intern", "job", "work"),
         ("education", "academic", "qualification", "degree", "studies", "study", "studied", "graduated",
          "college", "university", "school"),
         ("certification", "certificate", "course", "training", "licence", "license"),
         ("achievement", "award", "honour", "honor", "accomplishment"), ("language",), ("publication", "paper"),
         ("objective", "summary", "profile", "bio"), ("contact", "email", "phone", "mobile", "linkedin", "github"),
         ("interest", "hobby", "hobbies"), ("reference",), ("activity", "extracurricular", "volunteering", "volunteer")]
_CANONICAL = {stem(w): group[0] for group in _SAME for w in group}
_SECTION_HEADS = set(_CANONICAL) - {stem(w) for w in ("email", "phone", "mobile", "linkedin", "github")}
_EXTRA = {stem(w) for w in """technical professional personal key core relevant work about me and details history
    background academic soft programming additional career information positions
    responsibility curricular co of other major""".split()}
_FILE_WORDS = {stem(w) for w in """file document doc pdf csv docx upload uploaded attachment attached sheet spreadsheet
    dataset data table""".split()}
FILLER = {stem(w) for w in """explain describe elaborate summarize summarise summary overview brief briefly detail
    detailed content contain say inside list listed mention mentioned main key point idea
    finding takeaway information info short full complete entire whole section name given
    present include included his her know done build built make made did worked want need
    let us help understand find get see read analyse analyze analysis review something
    everything anything candidate person guy ok hi hello simple word words also wise""".split()}
_PRECISE = re.compile(r"\b(how many|how much|how long|how old|when|where|why|whose|average|total|most|least|highest"
                      r"|lowest|latest|newest)\b", re.I)
EXPLAIN = re.compile(r"\b(explain|describe|elaborate|summar\w+|overview|tell me|brief\w*|about|key points|main points|"
                     r"main ideas|takeaways)\b", re.I)
_CONTACT = {"email": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "phone": r"\+?\(?\d[\d ()-]{7,}\d",
            "linkedin": r"\S*linkedin\.com\S*", "github": r"\S*github\.com\S*"}
_CONTACT_WORDS = {"email": "email", "mail": "email", "gmail": "email", "phone": "phone", "mobile": "phone",
                  "telephone": "phone", "linkedin": "linkedin", "github": "github"}
_NUMBER = {stem(w) for w in [*_CONTACT_WORDS, "number", "id", "address", "contact", "no", "link", "profile"]}
_ITEM = re.compile(r"\(?\d{1,2}[.)]\s")
# "Where did Asha study?" is answered by the education section, and "where did Asha work?" by the experience section.
_PLACE = re.compile(r"\bwhere (?:did|does|do|has|have|is|was)\b.*\b(?:stud(?:y|ied|ying)|graduated?|work(?:s|ed|ing)?"
                    r"|intern(?:ship|ed)?|jobs?)\b", re.I)
_BULLET = re.compile(r"^[\s•●▪■◦○‣∙·*\-–—➢➤✓►]+")
MAX_LINES, MAX_SECTIONS = 30, 9


@dataclass
class Section:
    title: str
    page: int | None
    lines: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(filter(None, [self.title, *self.lines]))


@dataclass
class File:
    id: str
    name: str
    created: datetime
    lines: list[tuple[str, int | None]]
    sections: list[Section] = field(default_factory=list)

    @property
    def is_profile(self) -> bool:
        """True for a resume or a file with the same outline."""
        return len({s.title for s in self.sections if s.title and _known(s.title)}) >= 2

    @property
    def words(self) -> set[str]:
        """Words that stand for this file: those of its name, and of its first line, often a title or a person."""
        first = self.lines[0][0] if self.lines else ""
        title = first if len(first.split()) <= 6 else ""
        return _words(re.sub(r"\.\w+$", "", self.name)) | _words(title) | ({"resum"} if self.is_profile else set())

    def item(self, section: Section) -> dict:
        return {"source_type": "document", "source_name": self.name, "source_ref": self.id, "page_number": section.page,
                "text": section.text, "retrieval_score": 0.95, "meta": {"section": section.title}}


def _words(text: str) -> set[str]:
    found = {stem(w) for w in re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))
             if w not in STOPWORDS and len(w) > 1}
    return {"resum" if w in ("cv", "resume", "resum") else w for w in found}


def _apart(heading: str) -> str:
    """Separate the words of "WORKEXPERIENCE", which is left of a heading that had a space between all letters."""
    allowed = _SECTION_HEADS | _EXTRA
    for word in re.findall(r"[A-Z]{8,}", heading):
        if stem(word.lower()) not in allowed:
            for n in range(3, len(word) - 2):
                if stem(word[:n].lower()) in allowed and stem(word[n:].lower()) in allowed:
                    heading = heading.replace(word, f"{word[:n]} {word[n:]}")
                    break
    return heading


def _key(heading: str) -> set[str]:
    return {_CANONICAL.get(w, w) for w in _words(_apart(heading))}


def _known(line: str) -> bool:
    """True for a usual heading of a resume, such as "Technical Skills"."""
    found = {stem(w) for w in re.findall(r"[a-z]+", _apart(line).lower())}
    return bool(found & _SECTION_HEADS) and found <= _SECTION_HEADS | _EXTRA


def _short(line: str) -> bool:
    words = len(line.split())
    return 3 < len(line) <= 48 and words <= 8 and line[-1] not in ".,;" and line[0].isalnum() and "|" not in line


def _sections(lines: list[tuple[str, int | None]]) -> list[Section]:
    def headings() -> list[int]:
        return [n for n, t in enumerate(texts) if t and _short(t) and _known(t)]

    def undecorated() -> list[str]:  # headings often have an icon or a line beside them
        return [t if _BULLET.match(t) else re.sub(r"^[^\w(+]+|[^\w.)%,;+#]+$", "", t) for t, _ in lines]
    texts = undecorated()
    known = headings()
    if len(known) < 2:  # "Skills: Python, SQL" on one line
        apart = []
        for text, page in lines:
            label = re.match(r"([A-Za-z][A-Za-z &/]{2,30}):\s+(\S.*)", text)
            apart += [(label[1], page), (label[2], page)] if label and _known(label[1]) else [(text, page)]
        lines = apart
        texts = undecorated()
        known = headings()
    if len(known) >= 2:
        # Other headings of the same file are written in the same style.
        upper = sum(texts[n].isupper() for n in known) > len(known) / 2
        starts = {n for n, t in enumerate(texts) if n in known or upper and t.isupper() and _short(t)
                  and len(re.findall("[A-Z]", t)) > 5 and not re.search(r"\d", t)}
    else:
        starts = {n for n, t in enumerate(texts[:-1]) if t and _short(t) and t[0].isupper() and not re.search(r"\d", t)
                  and len(texts[n + 1].split()) > 6}
    sections = [Section("", lines[0][1] if lines else None)]
    for n, (text, page) in enumerate(lines):
        if n in starts:
            sections.append(Section(_apart(texts[n]), page))
        else:
            sections[-1].lines.append(text)
    for section in sections:
        section.lines = _join_wrapped(section.lines)
        if section.title and not section.lines and not _known(section.title):  # a name at the top, not a heading
            section.title, section.lines = "", [section.title]
    return [s for s in sections if s.lines]


def _join_wrapped(lines: list[str]) -> list[str]:
    """Undo the line breaks that a PDF has inside a sentence."""
    width = max((len(line) for line in lines), default=0)
    joined: list[str] = []
    last = ""
    for line, following in zip(lines, [*lines[1:], ""], strict=False):
        continues = line[0].islower() or len(last) > 0.8 * width > 40 and last[-1] not in ".:;"
        is_title = line[0].isupper() and _short(line) and _BULLET.match(following)
        if joined and continues and not (is_title or _BULLET.match(line) or _ITEM.match(line)):
            joined[-1] += f" {line}"
        else:
            joined.append(line)
        last = line
    return joined


async def load(document_ids: list[str] | None) -> list[File]:
    """The readable files, the newest first."""
    query = select(Document).where(Document.status == "indexed").order_by(Document.created_at.desc()).limit(60)
    if document_ids:
        query = query.where(Document.id.in_(document_ids))
    files = []
    async with SessionLocal() as db:
        for document in list(await db.scalars(query)):
            lines: list[tuple[str, int | None]] = []
            for chunk in await db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == document.id)
                                          .order_by(DocumentChunk.chunk_index).limit(60)):
                new = [" ".join(t.split()) for t in chunk.text.split("\n") if t.strip(" \t•●▪*-–")]
                # Passages overlap, so the start of one repeats the end of the one before.
                before = [t for t, _ in lines[-len(new):]]
                same = next((n for n in range(min(len(new), len(before)), 0, -1) if before[-n:] == new[:n]), 0)
                if not same and new and before:  # the overlap can also begin inside a line
                    same = int(len(new[0]) > 10 and before[-1].endswith(new[0]))
                lines += [(t, chunk.page_number) for t in new[same:]]
            files.append(File(document.id, document.filename, document.created_at, lines, _sections(lines)))
    return files


@dataclass
class Request:
    """What a question asks for."""
    kind: str  # "file", "section", "topic", or "missing" for a section that no resume here has
    file: File | None = None
    sections: list[tuple[File, Section]] = field(default_factory=list)


def _contact(question: str, files: list[File], named: File | None) -> list[tuple[File, Section]]:
    """Lines with an e-mail address, a phone number or a profile link, when the question asks for one."""
    kinds = {_CONTACT_WORDS[w] for w in re.findall(r"[a-z]+", question.lower().replace("e-mail", "email"))
             if w in _CONTACT_WORDS}
    general = [f for f in files if f.is_profile]  # other files are full of numbers that look like phone numbers
    for file in [named] if named else general if not _words(question) - FILLER - _NUMBER else []:
        found = {}
        for kind in sorted(kinds):
            for section in file.sections:
                for line in section.lines:
                    match = re.search(_CONTACT[kind], line, re.I)
                    if match and (kind != "phone" or len(re.sub(r"\D", "", match[0])) >= 10
                                  and not re.search(r"\d{4}-\d\d-\d\d", match[0])):
                        found.setdefault(kind, (file, Section("", section.page, [match[0].strip(" |,;")])))
        if found:
            return list(found.values())
    return []


def _loose_section(file: File, wanted: set[str]) -> Section | None:
    """The lines after a short line with the wanted word, for headings such as "Major Projects Undertaken (2)"."""
    texts = [show_line(line) for line, _ in file.lines]
    for n, text in enumerate(texts[:-1]):
        if 0 < len(text.split()) <= 5 and _key(text) & wanted and text[-1] not in ".,;":
            following = file.lines[n + 1:n + 13]
            end = next((i for i, (line, _) in enumerate(following) if i and _short(line) and _known(line)), None)
            return Section(text, file.lines[n][1], _join_wrapped([line for line, _ in following[:end]]))
    return None


def understand(question: str, files: list[File]) -> Request | None:
    """Recognise questions that a file or a section answers as a whole. None for all others."""
    asked = _words(question)
    if not asked or _PRECISE.search(question) and not _PLACE.search(question):
        return None
    ranked = sorted(files, key=lambda f: -len(asked & f.words))  # stable, so the newest file wins a tie
    named = ranked[0] if ranked and asked & ranked[0].words else None
    if contact := _contact(question, files, named):
        return Request("section", contact[0][0], contact)
    rest = asked - FILLER - _FILE_WORDS - (named.words if named else set())
    if named and not rest:
        return Request("file", named)
    if not rest and asked & _FILE_WORDS and files:
        return Request("file", files[0])  # "explain this file" means the one added last
    wanted = {_CANONICAL.get(w, w) for w in asked - FILLER - _FILE_WORDS} if not named else \
        {_CANONICAL.get(w, w) for w in rest}
    for file in [named] if named else files:
        # A person named in the question is not part of the heading, but has to be in the file.
        found = [s for s in file.sections if s.title and _key(s.title) & wanted]
        covered = set().union(*(_key(s.title) for s in found)) | {_CANONICAL.get(w, w) for w in file.words}
        if found and wanted <= covered:
            return Request("section", file, [(file, s) for s in found])
    if wanted and wanted <= {group[0] for group in _SAME}:
        for file in [named] if named else files:
            if section := _loose_section(file, wanted):
                return Request("section", file, [(file, section)])
    people = [f for f in files if f.is_profile]
    if people and wanted and wanted <= {group[0] for group in _SAME} and (named in people or not named):
        return Request("missing")  # a resume without this section
    return Request("topic") if EXPLAIN.search(question) else None


def about_person(question: str, files: list[File]) -> bool:
    """Questions about somebody whose resume is here must not go to a web search: that would send out a name, and find
    another person with the same one."""
    asked = set(re.findall(r"[a-z]+", question.lower()))
    people = [f for f in files if f.is_profile]
    words = {"he", "she", "his", "her", "him", "candidate", "resume", "cv"}
    return bool(people) and bool(asked & words or any(_words(question) & (f.words - FILLER) for f in people))


def show_line(line: str) -> str:
    return _BULLET.sub("", line).strip()


def section_lines(section: Section) -> list[str]:
    return [t for line in section.lines[:MAX_LINES] if len(t := show_line(line)) > 1]


async def _table_overview(file: File, datasets: list[dict]) -> list[tuple[str, dict]]:
    """What a table holds, from queries on it."""
    result = []
    for data in [d for d in datasets if d["filename"] == file.name][:3]:
        columns, table = data["columns"], tables.quote(data["table"])
        dates = next((c for c in columns if c["type"] == "DATE"), None)
        numbers = [c for c in columns if c["type"] in ("INTEGER", "REAL") and "id" not in tables.words(c["name"])]
        groups = [c for c in columns if c["type"] == "TEXT" and 1 < len(c.get("values", [])) <= 12]
        names = ", ".join(c["name"].replace("_", " ") for c in columns)
        parts = ["COUNT(*) AS row_count"]
        if dates:
            day = tables.quote(dates["name"])
            parts += [f"MIN({day}) AS first_date", f"MAX({day}) AS last_date"]
        try:
            item = await run_sql(f"SELECT {', '.join(parts)} FROM {table}", [data])
            row = item["meta"]["rows"][0]
            period = f", from **{row[1]}** to **{row[2]}**" if dates else ""
            result.append((f"The table has **{tables.show(row[0])}** rows{period}. Its columns are: {names}.", item))
            for number in numbers[:2]:
                column, rate = tables.quote(number["name"]), tables.is_rate(number["name"])
                label = number["name"].replace("_", " ")
                item = await run_sql(f"SELECT {'ROUND(AVG' if rate else 'ROUND(SUM'}({column}), 2) AS result, "
                                     f"MIN({column}) AS smallest, MAX({column}) AS largest FROM {table}", [data])
                value, low, high = map(tables.show, item["meta"]["rows"][0])
                kind = "" if label.startswith("average") else "average " if rate else "total "
                result.append((f"The {kind}{label} is **{value}**. "
                               f"Single rows range from **{low}** to **{high}**.", item))
            for group in groups[:2] if numbers else []:
                column, by = tables.quote(numbers[0]["name"]), tables.quote(group["name"])
                total = "AVG" if tables.is_rate(numbers[0]["name"]) else "SUM"
                item = await run_sql(f"SELECT {by}, ROUND({total}({column}), 2) AS result FROM {table} "
                                     f"GROUP BY {by} ORDER BY 2 DESC", [data])
                ranking = ", ".join(f"{r[0]} **{tables.show(r[1])}**" for r in item["meta"]["rows"][:6])
                measure, name = (c["name"].replace("_", " ") for c in (numbers[0], group))
                result.append((f"{measure.capitalize()} by {name}: {ranking}.", item))
        except (ToolError, IndexError):
            continue
    return result


async def central_sentences(sentences: list[str], count: int, query: str = "") -> list[int]:
    """The sentences closest to a question, or without one to the average meaning of all, in their original order."""
    vectors = await models.embed(sentences)
    target = (await models.embed([query], query=True))[0] if query else vectors.mean(axis=0)
    picked: list[int] = []
    for i in np.argsort(-(vectors @ target)):
        if all(float(vectors[i] @ vectors[j]) < 0.85 for j in picked):
            picked.append(int(i))
        if len(picked) == count:
            break
    return sorted(picked)


def prose(text: str) -> list[str]:
    return [s for s in split_sentences(re.sub(r"(?<=[a-z,])\n(?=[a-z])", " ", text))
            if 6 <= len(s.split()) <= 60 and s[-1] in ".!?" and " | " not in s]


async def overview(file: File, datasets: list[dict]) -> list[tuple[str, dict]]:
    """Describe a file. Returns statements, each with the evidence that it is quoted from."""
    if file.is_profile:  # show what each section says
        result = []
        for section in file.sections[:MAX_SECTIONS]:
            lines, length = [], 0
            for line in section_lines(section):
                if lines and length + len(line) > 320:
                    break
                lines.append(line)
                length += len(line)
            title = f"**{section.title}**: " if section.title else ""
            result.append((title + " · ".join(lines), file.item(section)))
        return result
    owner = [(s, section) for section in file.sections for s in prose("\n".join(section.lines))][:80]
    result = []
    if len(owner) >= 2:
        for i in await central_sentences([s for s, _ in owner], 6):
            result.append((owner[i][0], file.item(owner[i][1])))
    result += await _table_overview(file, datasets)
    if not result and file.sections:
        result = [(line, file.item(s)) for s in file.sections for line in section_lines(s)][:12]
    return result
