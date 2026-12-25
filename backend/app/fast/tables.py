"""Turns a question about a table into SQL with rules, by matching its words to column names and stored values.

It returns nothing when it cannot account for the question's words, so that other sources are tried instead of
reporting a number that answers a different question. The SQL still goes through the same checks as the language
model's SQL, and runs read-only.
"""
import asyncio
import re
from calendar import month_abbr, month_name
from dataclasses import dataclass, field

from app.core.errors import ToolError
from app.retrieval.nlp import STOPWORDS, stem
from app.services.datasets import execute_read
from app.tools.database_query import run_sql

_MAX = {"most", "highest", "largest", "biggest", "greatest", "best", "maximum", "max", "top", "expensive", "longest"}
_MIN = {"least", "fewest", "lowest", "smallest", "worst", "minimum", "min", "cheapest", "shortest"}
_AVERAGE, _TOTAL = {"average", "mean", "avg"}, {"total", "sum", "altogether", "overall"}
_GENERIC = {"item", "thing", "record", "row", "entry", "detail", "information", "info", "list", "number", "count",
            "across", "combined", "using", "multiply", "multiplied", "by", "per", "each", "every", "value", "there",
            "exist", "data", "table", "dataset", "file", "say", "belong", "get", "want", "know", "find", "in",
            "respectively", "generated", "amount", "bought", "company", "business", "time", "placed", "place",
            "carry", "offer", "take", "receive", "come", "came", "compare",
            "work", "live", "based", "located"}
QUESTION_WORDS = _MAX | _MIN | _AVERAGE | _TOTAL | _GENERIC | {m.lower() for m in (*month_name, *month_abbr)}
_KNOWN = {stem(w) for w in _MAX | _MIN | _AVERAGE | _TOTAL | _GENERIC}
_SOLD = {"sold", "sell", "sel", "sale", "quantity", "qty"}
_PRICE = {"price", "pric", "cost", "expensive", "expensiv", "cheapest", "cheap", "worth"}
_REVENUE = {"revenue", "revenu", "turnover", "earning", "earned"}
_QUANTITY_COLUMN, _PRICE_COLUMN = {"unit", "quantity", "qty"}, {"price", "pric", "cost"}
_REASON = re.compile(r"^\s*(why|how (?!many|much|often|long)\w+)\b|\b(cause|caused|reason|because|explain)\b", re.I)
_RATE = re.compile(r"rate|average|avg|price|percent|ratio|days|score|months|age", re.I)
_MONTHS = {n.lower(): i for i, n in enumerate(month_name) if n} | {n.lower(): i for i, n in enumerate(month_abbr) if n}
_MORE = re.compile(r"\b(more than|over|above|greater than|at least|less than|under|below|fewer than|at most)\s+"
                   r"[$€£]?(\d[\d,]*(?:\.\d+)?)", re.I)
_SIGN = {"more than": ">", "over": ">", "above": ">", "greater than": ">", "at least": ">=", "less than": "<",
         "under": "<", "below": "<", "fewer than": "<", "at most": "<="}


def words(text: str) -> list[str]:
    return [stem(t) for t in re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))]


def is_rate(name: str) -> bool:
    return bool(_RATE.search(name))


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def literal(value) -> str:
    return "'" + str(value).replace("'", "''") + "'"


@dataclass
class View:
    """One table, or two tables joined on a column that is unique in the second."""
    source: str
    names: list[str]
    columns: list[dict]                       # with "sql", how to write the column
    revenue: str = ""                         # units * price, when both exist


@dataclass
class Plan:
    sql: str
    score: float
    kind: str
    label: str = ""
    scope: list[str] = field(default_factory=list)
    word: str = ""


def _views(datasets: list[dict]) -> list[View]:
    def columns(d: dict, prefix: str = "", skip: str = "") -> list[dict]:
        return [c | {"sql": prefix + quote(c["name"])} for c in d["columns"] if c["name"] != skip]

    def revenue(cols: list[dict]) -> str:
        units = next((c for c in cols if c["type"] in ("INTEGER", "REAL") and _QUANTITY_COLUMN & set(words(c["name"]))
                      and not _PRICE_COLUMN & set(words(c["name"]))), None)
        price = next((c for c in cols if c["type"] in ("INTEGER", "REAL")
                      and _PRICE_COLUMN & set(words(c["name"]))), None)
        return f"{units['sql']} * {price['sql']}" if units and price else ""

    views = [View(quote(d["table"]), [d["table"]], cols := columns(d), revenue(cols)) for d in datasets]
    for a in datasets[:12]:
        for b in datasets[:12]:
            for key in b["columns"]:
                unique = len(key.get("values", [])) == b["rows"] > 1
                if a is b or not unique or key["name"] not in {c["name"] for c in a["columns"] if c["type"] == "TEXT"}:
                    continue
                own = {c["name"] for c in a["columns"]}
                joined = columns(a, "a.") + [c for c in columns(b, "b.", key["name"]) if c["name"] not in own]
                views.append(View(f"{quote(a['table'])} AS a JOIN {quote(b['table'])} AS b ON a.{quote(key['name'])} = "
                                  f"b.{quote(key['name'])}", [a["table"], b["table"]], joined, revenue(joined)))
    return views


def _until_verb(phrase: str) -> list[str]:
    noun_phrase = []
    for word in phrase.lower().split():
        if word in STOPWORDS or stem(word) in _SOLD | _KNOWN | _REVENUE:
            break
        noun_phrase += words(word)
    return noun_phrase


def _contains(sequence: list[str], part: list[str]) -> bool:
    return any(sequence[i:i + len(part)] == part for i in range(len(sequence) - len(part) + 1)) if part else False


def _values(question: str, view: View) -> list[tuple[dict, list[str]]]:
    """Stored values that the question names, grouped by column."""
    tokens, found = words(question), []
    for column in (c for c in view.columns if c["type"] == "TEXT"):
        if "values" in column:
            options = column["values"]
        elif len(view.names) == 1:
            # Too many values to keep in memory: let the database look for the ones in the question.
            rows = execute_read(f"SELECT DISTINCT {column['sql']} FROM {view.source} WHERE LENGTH({column['sql']}) > 2 "
                                f"AND INSTR(:question, LOWER({column['sql']})) > 0 LIMIT 5",
                                {"question": question.lower()})[1]
            options = [r[0] for r in rows]
        else:
            continue
        matches = [v for v in options if len(v) > 1 and _contains(tokens, words(v))]
        # "Paper" is part of "A4 Paper", so it was not named separately.
        matches = [v for v in matches if not any(v != w and _contains(words(w), words(v)) for w in matches)]
        if matches:
            found.append((column, matches))
    return sorted(found, key=lambda f: -len(f[1][0]))


def _dates(question: str, view: View) -> tuple[list[str], list[str], set[str], bool]:
    """Conditions for the months, quarters and years in the question. The last value is False if none can match."""
    tokens = re.findall(r"[a-z0-9]+", question.lower())
    years = [t for t in tokens if re.fullmatch(r"(?:19|20)\d\d", t)]
    quarters = [int(t[1]) for t in tokens if re.fullmatch(r"q[1-4]", t)]
    # "may" and "mar" are also ordinary words, so short forms and "may" need a capital letter.
    months = [_MONTHS[t] for t in tokens if t in _MONTHS and (len(t) > 3 or t.capitalize() in question)]
    used = {t for t in tokens if t in years or re.fullmatch(r"q[1-4]", t) or t in _MONTHS}
    if not years and not quarters and not months:
        return [], [], set(), True
    column = next((c for c in view.columns if c["type"] == "DATE" and "min" in c), None)
    if column is None:
        named = set(words(" ".join(view.names)))
        return [], [], used, all(t in named for t in used)
    conditions, scope = [], []
    if years:
        if not any(str(column["min"])[:4] <= y <= str(column["max"])[:4] for y in years):
            return [], [], used, False
        conditions.append(f"STRFTIME('%Y', {column['sql']}) IN ({', '.join(map(literal, years))})")
    if numbers := sorted({m for q in quarters for m in range(q * 3 - 2, q * 3 + 1)} | set(months)):
        conditions.append(f"STRFTIME('%m', {column['sql']}) IN ({', '.join(literal(f'{m:02}') for m in numbers)})")
    scope.append(" ".join([*(f"Q{q}" for q in quarters), *(month_name[m] for m in months), *years]))
    return conditions, scope, used, True


def _plan(question: str, context: str, view: View, other_words: set[str]) -> Plan | None:
    raw = set(re.findall(r"[a-z]+", question.lower()))
    content = {stem(t) for t in re.findall(r"[a-z0-9]+", question.lower()) if t not in STOPWORDS and len(t) > 1}
    table_words = set(words(" ".join(view.names)))
    explained = content & (_KNOWN | table_words)
    conditions, scope, date_words, possible = _dates(question, view)
    if not possible:
        return None
    explained |= {stem(w) for w in date_words}
    dated = next((c for c in view.columns if c["type"] == "DATE"), None)
    month = dated and {"name": "month", "type": "TEXT", "sql": f"STRFTIME('%Y-%m', {dated['sql']})"}
    explained |= {"month"} if month else set()
    values = _values(question, view)
    if not values and context:
        # "there" may stand for a place that this table knows under the name used in the question before.
        values = _values(context, view)[:1]
        explained |= content & set(words(context)) if values else set()
    for column, chosen in values:
        conditions.append(f"{column['sql']} IN ({', '.join(map(literal, chosen))})" if len(chosen) > 1 else
                          f"{column['sql']} = {literal(chosen[0])}")
        scope += chosen
        explained |= set(words(" ".join(chosen)))
    filtered = {c["name"] for c, _ in values}

    # Columns named in the question, the best match first.
    named: list[tuple[int, dict]] = []
    for column in view.columns:
        parts = set(words(column["name"])) - {"id", "name", "of", "the"}
        overlap = parts & content
        if parts & _PRICE_COLUMN and not content & _PRICE and overlap <= _QUANTITY_COLUMN:
            overlap = set()  # "units sold" is not about the unit price
        if not overlap and column["type"] != "TEXT":
            if parts & _QUANTITY_COLUMN and not parts & _PRICE_COLUMN and content & _SOLD:
                overlap = content & _SOLD
            elif parts & _PRICE_COLUMN and content & _PRICE:
                overlap = content & _PRICE
        if overlap:
            named.append((len(overlap) * 10 - len(parts), column))
            explained |= overlap
    named_columns = [c for _, c in sorted(named, key=lambda n: -n[0])]
    if content & _SOLD and any(_QUANTITY_COLUMN & set(words(c["name"])) for c in named_columns):
        explained |= content & _SOLD

    # "order 1001" selects a row by its number.
    for number in (n for n in re.findall(r"\b\d{2,}\b", _MORE.sub("", question)) if n not in date_words):
        for column in view.columns:
            if column["type"] == "INTEGER" and set(words(column["name"])) & content and "id" in words(column["name"]):
                conditions.append(f"{column['sql']} = {number}")
                scope.append(f"{column['name'].replace('_id', '').replace('_', ' ')} {number}")
                explained |= {number}
                filtered.add(column["name"])

    wants_revenue = bool(content & _REVENUE) and bool(view.revenue)
    explained |= content & _REVENUE if wants_revenue else set()
    numeric = [c for c in named_columns if c["type"] in ("INTEGER", "REAL") and "id" not in words(c["name"])]
    texts = [c for c in named_columns if c["type"] == "TEXT"]
    measure = view.revenue if wants_revenue else numeric[0]["sql"] if numeric else ""
    label = "revenue" if wants_revenue else numeric[0]["name"].replace("_", " ") if numeric else ""
    rate = bool(numeric and not wants_revenue and _RATE.search(numeric[0]["name"]))
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    compared = _MORE.search(question)
    if compared:
        explained |= set(words(compared[2]))
    explained |= content & {w for c in view.columns for w in words(c["name"])}
    unexplained = content - explained
    if unexplained - other_words:
        return None  # a number that ignores part of the question would be a wrong answer
    score = 1 - len(unexplained) / max(len(content), 1) + (0.1 if measure else 0) - 0.03 * (len(view.names) - 1)
    if score < 0.6 or _REASON.search(question) or not (measure or conditions or texts or content & table_words):
        return None

    # The column to answer with is the noun after "which" or "each": the last word in "which product category".
    nouns = [w for m in re.findall(r"\b(?:which|what|each|every|per|by)\s+((?:\w+\s+){0,2}\w+)", question, re.I)
             for w in reversed(_until_verb(m))]
    target = next((c for noun in nouns for c in texts if noun in words(c["name"]) and c["name"] not in filtered), None)
    if target is None and "month" in nouns and month:
        target = month
    each = bool(raw & {"each", "every", "per", "by"}) and "multiplied" not in raw
    down, up = raw & _MAX, raw & _MIN
    if nouns and target is None and raw & {"which", "each"} and not texts and not content & table_words:
        return None
    # What one row is, in the question's own word: "customers" for the table customers, "orders" for order_id.
    row_words = table_words | {w for c in view.columns if "id" in words(c["name"]) for w in words(c["name"])}
    rows_of = next((w for w in re.findall(r"[a-z]+", question.lower()) if stem(w) in row_words), "")
    how_many = bool(re.search(r"\bhow many\b|\b(?:the|total) number of\b|^count\b", question, re.I))
    total = "AVG" if raw & _AVERAGE and not rate else "SUM"

    def aggregate(value: str) -> str:
        return f"ROUND({'AVG' if rate else total}({value}), 2)"

    if compared and measure:
        name = target or next((c for c in view.columns if c["type"] == "TEXT" and c["name"] not in filtered), None)
        limit = f"{_SIGN[compared[1].lower()]} {compared[2].replace(',', '')}"
        if name:
            joiner = " AND " if where else " WHERE "
            value = measure if rate else aggregate(measure)
            start = f"SELECT {name['sql']}, {value} AS {quote(label)} FROM {view.source}"
            sql = (f"{start}{where}{joiner}{measure} {limit}" if rate else
                   f"{start}{where} GROUP BY {name['sql']} HAVING {aggregate(measure)} {limit}")
            return Plan(f"{sql} ORDER BY 2 DESC", score, "list", label, scope)
    if (down or up) and (target or measure):
        direction, word = ("ASC", "lowest") if up else ("DESC", "highest")
        if target and measure:
            single = len(target.get("values", [])) and "a." not in view.source and _one_row_each(view, target)
            value = measure if single else aggregate(measure)
            group = "" if single else f" GROUP BY {target['sql']}"
            sql = f"SELECT {_as(target)}, {value} AS {quote(label)} FROM {view.source}{where}{group}"
            return Plan(f"{sql} ORDER BY 2 {direction} LIMIT 5", score, "top",
                        label if single or rate else f"{'average' if total == 'AVG' else 'total'} {label}", scope, word)
        if target:
            if not rows_of:
                return None
            sql = (f"SELECT {_as(target)}, COUNT(*) AS row_count FROM {view.source}{where} GROUP BY {target['sql']} "
                   f"ORDER BY 2 {direction} LIMIT 5")
            return Plan(sql, score - 0.1, "top", f"number of {rows_of}", scope, word)
        name = next((c for c in view.columns if c["type"] == "TEXT" and c["name"] not in filtered), None)
        if name:
            return Plan(f"SELECT {name['sql']}, {measure} AS {quote(label)} FROM {view.source}{where} "
                        f"ORDER BY 2 {direction} LIMIT 5", score, "top", label, scope, word)
    if each and target and (measure or how_many):
        value = aggregate(measure) if measure else "COUNT(*)"
        return Plan(f"SELECT {_as(target)}, {value} AS {quote(label or 'row_count')} FROM {view.source}{where} "
                    f"GROUP BY {target['sql']} ORDER BY 2 DESC", score, "list", label or "count", scope)
    if measure and (raw & (_TOTAL | _AVERAGE) or how_many or wants_revenue
                    or (content & _SOLD and not re.search(r"\b(which|what|who|list)\b", question, re.I))):
        kind = "average" if total == "AVG" or rate else "total"
        name = label if label.startswith(kind) else f"{kind} {label}"
        return Plan(f"SELECT {aggregate(measure)} AS {quote(name)} FROM {view.source}{where}", score, "value", name,
                    scope)
    if how_many and not unexplained:
        counted = next((c for c in texts if c["name"] not in filtered and not set(words(c["name"])) & table_words),
                       None)
        what = f"COUNT(DISTINCT {counted['sql']})" if counted else "COUNT(*)"
        noun = f"different {counted['name'].replace('_', ' ')} values" if counted else rows_of or "matching rows"
        return Plan(f"SELECT {what} AS row_count FROM {view.source}{where}", score, "count", noun, scope)
    if conditions and not unexplained:
        shown = [c for c in named_columns if c["name"] not in filtered and "id" not in words(c["name"])]
        if not shown and not rows_of and not content & {"detail", "information", "info"}:
            return None
        chosen = [c for c in view.columns if c["name"] in filtered or c in shown] if shown else view.columns
        return Plan(f"SELECT DISTINCT {', '.join(c['sql'] for c in chosen)} FROM {view.source}{where} LIMIT 20", score,
                    "rows", "", scope)
    if texts and re.search(r"\b(list|which|what)\b", question, re.I) and not unexplained:
        return Plan(f"SELECT DISTINCT {texts[0]['sql']} FROM {view.source} ORDER BY 1", score - 0.2, "rows", "", scope)
    return None


def _as(column: dict) -> str:
    return f"{column['sql']} AS month" if column["name"] == "month" else column["sql"]


def _one_row_each(view: View, column: dict) -> bool:
    rows = execute_read(f"SELECT 1 FROM {view.source} GROUP BY {column['sql']} HAVING COUNT(*) > 1 LIMIT 1", {})[1]
    return not rows


def candidates(question: str, datasets: list[dict], context: str = "") -> list[Plan]:
    """Possible queries for a question, the best first. Empty when the tables do not cover it."""
    # "customer complaints" may use a word that only the table customers has.
    table_words = set(words(" ".join(d["table"] for d in datasets)))
    plans = [p for view in _views(datasets) if (p := _plan(question, context, view, table_words))]
    return sorted(plans, key=lambda p: -p.score)


def show(value) -> str:
    if isinstance(value, float):
        value = int(value) if value.is_integer() else round(value, 2)
    return f"{value:,}" if isinstance(value, int | float) and abs(value) >= 10_000 else str(value)


def explain(plan: Plan, columns: list[str], rows: list, percent: set[str]) -> tuple[str, list[str]]:
    """Say what a result shows. Returns the short answer and the sentences, which only use returned values."""
    def bold(value, name: str) -> str:
        return f"**{show(value)}{'%' if name.replace('_', ' ') in percent else ''}**"

    place = f" ({', '.join(plan.scope)})" if plan.scope else ""
    if plan.kind == "top":
        best = [r for r in rows if r[1] == rows[0][1]]
        names = " and ".join(str(r[0]) for r in best)
        verb = "have" if len(best) > 1 else "has"
        return names, [f"**{names}** {verb} the {plan.word} {plan.label}{place}: {bold(rows[0][1], plan.label)}."]
    if plan.kind in ("value", "count"):
        value = show(rows[0][0])
        if plan.kind == "count":
            return value, [f"The number of {plan.label}{place} is **{value}**."]
        return value, [f"The {plan.label}{place} is **{value}**."]
    if plan.kind == "list":
        return ", ".join(str(r[0]) for r in rows[:3]), [f"**{r[0]}**: {plan.label} {bold(r[1], plan.label)}"
                                                        for r in rows]
    names = [c.replace("_", " ") for c in columns]
    if len(names) == 1:
        return str(rows[0][0]), [f"**{r[0]}**" for r in rows]
    filters = [str(v) for v in rows[0] if str(v) in plan.scope]
    others = [(n, v) for n, v in zip(names, rows[0], strict=True) if str(v) not in plan.scope]
    if len(rows) == 1 and filters and len(others) == 1:
        name, value = others[0]
        return show(value), [f"The {name} for {', '.join(filters)} is {bold(value, name)}."]
    shown = [", ".join(f"{n} {bold(v, n)}" for n, v in zip(names, r, strict=True) if v is not None) for r in rows]
    # Later questions build on the value that was asked for, which is the last text column.
    return next((str(v) for v in reversed(rows[0]) if isinstance(v, str)), show(rows[0][-1])), shown


async def answer(question: str, datasets: list[dict], context: str = "") -> tuple[dict, str, list[str]] | None:
    """Run the best query that returns something. Returns the evidence, the short answer and the sentences."""
    percent = {c["name"].replace("_", " ") for d in datasets for c in d["columns"] if c.get("unit") == "percent"}
    for plan in (await asyncio.to_thread(candidates, question, datasets, context))[:4]:
        try:
            item = await run_sql(plan.sql, datasets, question)
        except ToolError:
            continue
        rows = item["meta"]["rows"]
        if item.pop("empty") or (plan.kind == "count" and not rows[0][0]):
            continue
        item["retrieval_score"] = round(min(1.0, plan.score), 2)
        short, sentences = explain(plan, item["meta"]["columns"], rows, percent)
        return item, short, sentences
    return None
