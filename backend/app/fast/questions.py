"""Splits a question into lookups with rules, and fills in what an earlier lookup found."""
import re
from dataclasses import dataclass, field

_NEXT = re.compile(r"[,;]?\s+and\s+(?=(?:(?:in|at|by|for|to|from)\s+)?"
                   r"(?:who|whom|whose|what|when|where|why|which|how)\b(?!\s+(?:many|much)\s*\??$))"
                   r"|(?<=\?)\s+(?=\w)", re.I)
_EXTREME = r"(?:most|least|fewest|highest|lowest|largest|smallest|biggest|best|worst|cheapest)"
_DESCRIBED = re.compile(rf"\bthe\s+((?:[\w-]+\s+){{0,2}}?[\w-]+)\s+(that|which|with|who)\s+"
                        rf"([^,?]*?\b{_EXTREME}\b[^,?]*)", re.I)
_BACK = re.compile(r"\b(that|this|the same)\s+(region|\w+)\b|\b(its|their|his|her)\b|\b(there)\b|\b(it|they|them)\b",
                   re.I)
_ABOUT = re.compile(r"^(?:and|what about|how about|and what about|and for)\s+(?:the\s+|for\s+)?(.{2,80}?)\??$", re.I)
_WRAPPERS = [(re.compile(p, re.I), r) for p, r in (
    (r"^(?:please |can you |could you |tell me |show me |i want to know |do you know )+", ""),
    (r"^(?:what|how) (?:does|do) (?:our|the|my|this) [\w ]{0,30}?"
     r"(?:say|describe|states?)(?: that)? (?:about )?"
     r"(.+?) is\b",
     r"What is \1"),
    (r"^(?:what|how) (?:does|do) (?:our|the|my|this) [\w ]{0,30}?(?:document|handbook|file|report|review)s?"
     r" (?:say about|describe) (.+?)\??$", r"What is \1?"),
    (r"^what does (?:wikipedia|the web|the internet) say (?:about )?(.+?)(?: is)?\??$", r"What is \1?"))]
WEB = re.compile(r"\b(wikipedia|internet|online|on the web|latest|newest|today)\b", re.I)
FILES = re.compile(r"\b(our|my|uploaded)\b.*\b(documents?|handbook|files?|report|review)\b", re.I)
_PLACES = {"region", "area", "zone", "branch", "division", "department", "team", "hub", "segment"}
PRIVATE = re.compile(r"\b(our|my|we|us)\b", re.I)
SUMMARY = re.compile(r"\b(summar(?:y|ise|ize)|overview|(?:main|key) (?:points|ideas|findings|takeaways))\b|"
                     r"\bwhat (?:is|are) .{0,60}\babout\??$", re.I)


@dataclass
class Lookup:
    question: str
    depends_on: list[int] = field(default_factory=list)
    noun: str = ""      # what the earlier answer is, such as "region"
    hint: str = ""      # "web" or "documents" when the wording asks for one


def _sentence(text: str) -> str:
    text = text.strip(" ,;?")
    return text[:1].upper() + text[1:] + "?"


def split(question: str, limit: int) -> list[Lookup]:
    """Separate questions joined by "and", and questions whose subject has to be found first."""
    lookups: list[Lookup] = []
    parts = [p for p in _NEXT.split(question) if p and len(p.strip()) > 2]
    if any(len(p.split()) < 3 for p in parts):  # "... and why?" belongs to the question before it
        parts = [question]
    for part in parts:
        hint = "web" if WEB.search(part) else "documents" if FILES.search(part) else ""
        described = _DESCRIBED.search(part)
        # "Which is the region with the most X" already asks for the region itself.
        if described and re.match(r"\s*(which|what)\s+(is|was|are|were)\s+$", part[:described.start()], re.I):
            described = None
        if described:
            noun, link, rest = described.groups()
            first = f"Which {noun} {'has ' if link.lower() == 'with' else ''}{rest}"
            lookups.append(Lookup(_sentence(first), hint=hint))
            asked = part[:described.start()] + "{}" + part[described.end():]
            lookups.append(Lookup(_sentence(asked), [len(lookups) - 1], noun, hint))
        elif lookups and (back := _BACK.search(part)):
            lookups.append(Lookup(_sentence(part), [len(lookups) - 1], (back[2] or "").lower(), hint))
        else:
            lookups.append(Lookup(_sentence(part), hint=hint))
    return lookups[:limit] or [Lookup(question)]


def fill(lookup: Lookup, answer: str) -> str:
    """Put the answer of the earlier lookup into the question."""
    noun = lookup.noun.split()[-1] if lookup.noun else ""
    named = f"the {answer} {noun}" if noun.lower() in _PLACES and noun.lower() not in answer.lower() else answer
    if "{}" in lookup.question:
        return lookup.question.replace("{}", named, 1)

    def replace(m: re.Match) -> str:
        return named if m[1] or m[5] else f"in {answer}" if m[4] else answer
    return _BACK.sub(replace, lookup.question, count=1)


def plain(question: str) -> str:
    """Remove polite and indirect wording, which confuses a reader trained on direct questions."""
    for pattern, replacement in _WRAPPERS:
        question = pattern.sub(replacement, question).strip()
    return question[:1].upper() + question[1:]


def follow_up(question: str, history: list[dict]) -> str:
    """Complete a follow-up such as "What about electronics?" from the question and answer before it."""
    asked = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
    answered = next((m["content"] for m in reversed(history) if m["role"] == "assistant"), "")
    if about := _ABOUT.match(question.strip()):
        if asked and not re.match(r"(who|what|when|where|why|which|how)\b", about[1], re.I):
            changed, count = re.subn(r"^(.*\b(?:for|in|of|about|does|did)\s+(?:the\s+)?)[^?]+\??$",
                                     lambda m: f"{m[1]}{about[1]}?", asked, flags=re.I)
            return changed if count else question
    found = re.search(r"\*\*(.+?)\*\*", answered)
    if found and len(split(question, 5)) == 1 and _BACK.search(question):
        return fill(Lookup(question, [0], ""), found[1])
    return question
