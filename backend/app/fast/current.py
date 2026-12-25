"""Questions about current events: turn "yesterday" into a date, and make a search query out of a question."""
import re
from datetime import date, timedelta
from difflib import SequenceMatcher

from app.fast.questions import plain
from app.retrieval.nlp import content_tokens, stem

_DAYS = [(re.compile(r"\b(?:the\s+)?day\s+before\s+yesterday(?:'?s)?\b", re.I), 2),
         (re.compile(r"\b(?:y[ea]st[ea]?r?d[ae]?y|last\s+night|yday)(?:'?s)?\b", re.I), 1),
         (re.compile(r"\b(?:to-?day|tonight)(?:'?s)?\b", re.I), 0)]
RELATIVE = re.compile("|".join(p.pattern for p, _ in _DAYS), re.I)
NEWS = re.compile(r"\b(news|headlines?|latest|breaking|scores?|score ?card|match(?:es)?|weather|election results?"
                  r"|right now|currently|this (?:week|month))\b", re.I)
HEADLINES = re.compile(r"\b(?:news|headlines?)\b", re.I)
RESULT = re.compile(r"\b(?:won|wins?|win over|winning|clinch\w*|seal(?:s|ed)?|beat|beats|defeat(?:s|ed)?|lost|draw"
                    r"|drawn|tied|(?:by|for) \d+ (?:runs?|wickets?|goals?))\b", re.I)
ASKS_RESULT = re.compile(r"\b(?:results?|scores?|won|win|winner|lost|beat)\b", re.I)
# Lines that announce or advertise instead of reporting.
FILLER = re.compile(
    r"\b(?:live (?:score|stream|cricket|updates?|blog)|how to watch|where to watch|when and where|follow|preview"
    r"|(?:latest|breaking|real-time) news|news feed|get (?:the|more|cricket|latest|live)"
    r"|check (?:out|the|full)"
    r"|find (?:the|out)|match details|full scorecard|predict\w*|playing xi|dream11|subscribe|sign up|click|toss"
    r"|what to expect|worth watching|win probability|stay (?:tuned|updated)|cookies?)\b", re.I)
# Words that say what kind of event it is, and that a report of the event often leaves out.
_KIND = {stem(w) for w in """cricket football match game score result news latest headline today yesterday vs versus won
    win winner series final update event happened happen current recent""".split()}
_LEAD = re.compile(
    r"^(?:please\s+|can you\s+|could you\s+)*(?:explain|describe|summari[sz]e|elaborate|discuss|tell|give|show|find"
    r"|search|get|know)?\s*(?:me|us)?\s*(?:an?\s+|the\s+)?(?:about|details?|overview|summary|information|info)?"
    r"\s*(?:about|of|on|for)?\s*(?:the\s+)?", re.I)


def written(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def with_date(question: str, today: date) -> tuple[str, date | None]:
    """Replace words such as "yesterday" by the date itself. Also returns that date."""
    for pattern, days in _DAYS:
        if pattern.search(question):
            day = today - timedelta(days=days)
            rest = " ".join(pattern.sub(" ", question).replace("?", " ").split())
            return f"{rest} {written(day)}", day
    return question, None


def query(question: str) -> str:
    """The words worth searching for: "explain about the X match" becomes "X match"."""
    short = _LEAD.sub("", plain(question), count=1).strip(" ?.")
    return short if len(short.split()) >= 2 else plain(question)


def mentions(text: str, day: date) -> bool:
    """True if a text names this day, in one of the usual ways to write a date."""
    month = rf"(?:{day:%B}|{day:%b}\.?)"
    n = rf"0?{day.day}(?:st|nd|rd|th)?"
    return bool(re.search(rf"\b{day.isoformat()}\b|\b{n}\s+{month}\b|\b{month}\s+{n}\b", text, re.I))


def subject(question: str, day: date | None) -> set[str]:
    """The words that a report must contain to be about this question, such as the two teams of a match."""
    words = set(content_tokens(query(question)))
    if day:
        words -= set(content_tokens(written(day)))
    return words - _KIND or words


def is_about(words: set[str], text: str) -> bool:
    """True if a text has most of these words. Spelling may differ a little: "shrilanka" is found in "Sri Lanka"."""
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    present = {stem(t) for t in tokens}
    pairs = present | {a + b for a, b in zip(tokens, tokens[1:], strict=False)}

    def found(word: str) -> bool:
        return word in present or len(word) > 5 and any(
            abs(len(word) - len(p)) <= 2 and SequenceMatcher(None, word, p).ratio() >= 0.85 for p in pairs)
    return sum(map(found, words)) >= max(1, 2 * len(words) / 3)
