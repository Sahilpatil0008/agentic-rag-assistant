"""Database Query Tool: the local model writes SQL, which is validated, parameterised and run read-only."""
import asyncio

import sqlglot
from sqlalchemy import select
from sqlglot import exp

from app.core.config import settings
from app.core.errors import ToolError, UnsafeQuery
from app.database.models import Dataset, Document
from app.database.session import SessionLocal
from app.retrieval.nlp import content_tokens
from app.services.datasets import execute_read

MAX_SCHEMA_TABLES = 6
_FORBIDDEN = (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command, exp.Pragma,
              exp.Attach, exp.Detach, exp.Merge, exp.Transaction, exp.Commit, exp.Rollback, exp.Into)
_FORBIDDEN_FUNCTIONS = {"load_extension", "readfile", "writefile", "randomblob", "zeroblob", "fts3_tokenizer"}


async def load_datasets(names: list[str] | None = None) -> list[dict]:
    """Datasets the agent may query, optionally limited to the user's selection (None means all)."""
    async with SessionLocal() as db:
        rows = (await db.execute(select(Dataset, Document.filename).join(Document))).all()
    return [{"table": d.table_name, "columns": d.columns, "rows": d.row_count, "filename": f}
            for d, f in rows if names is None or d.table_name in names]


def describe(dataset: dict, brief: bool = False) -> str:
    """Render a table for the model: names, types, and real values so filters match the stored spelling."""
    if brief:
        return f"{dataset['table']}({', '.join(c['name'] for c in dataset['columns'])})"
    lines = [f"TABLE {dataset['table']} -- {dataset['rows']} rows, from {dataset['filename']}"]
    for c in dataset["columns"]:
        if c.get("values"):
            note = "one of: " + ", ".join(repr(v) for v in c["values"])
        elif "min" in c:
            note = f"from {c['min']} to {c['max']}" + (f", in {c['unit']}" if c.get("unit") else "")
        else:
            note = "e.g. " + ", ".join(repr(v) for v in c.get("examples", []))
        lines.append(f"  {c['name']} {c['type']} -- {note}")
    return "\n".join(lines)


def relevant_schema(question: str, available: list[dict]) -> str:
    """Schema text for the prompt, limited to the best-matching tables when there are many."""
    wanted = set(content_tokens(question))

    def overlap(d: dict) -> int:
        return len(wanted & set(content_tokens(describe(d).replace("_", " "))))

    chosen = sorted(available, key=overlap, reverse=True)[:MAX_SCHEMA_TABLES]
    return "\n\n".join(describe(d) for d in chosen)


def validate_sql(sql: str, allowed_tables: set[str]) -> tuple[str, dict]:
    """Accept exactly one SELECT over allowed tables. Returns SQL with a row cap, and bound string parameters."""
    try:
        statements = [s for s in sqlglot.parse(sql, read="sqlite") if s is not None]
    except sqlglot.errors.SqlglotError as exc:
        raise UnsafeQuery(f"The SQL could not be parsed: {str(exc)[:150]}") from exc
    if len(statements) != 1:
        raise UnsafeQuery("Exactly one SQL statement is allowed.")
    tree = statements[0]
    if not isinstance(tree, exp.Select | exp.SetOperation):
        raise UnsafeQuery("Only SELECT queries are allowed.")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    allowed = {t.lower() for t in allowed_tables}
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN):
            raise UnsafeQuery(f"{node.key.upper()} is not allowed.")
        if isinstance(node, exp.Table):
            if node.db or node.catalog or node.name.lower() not in allowed | ctes:
                raise UnsafeQuery(f"Table '{node.sql()}' is not available.")
        if isinstance(node, exp.Anonymous) and node.name.lower() in _FORBIDDEN_FUNCTIONS:
            raise UnsafeQuery(f"Function {node.name} is not allowed.")
        if isinstance(node, exp.Placeholder | exp.Parameter):
            raise UnsafeQuery("Unexpected placeholder in SQL.")
    if not any(t.name.lower() in allowed for t in tree.find_all(exp.Table)):
        raise UnsafeQuery("The query must read from an available table.")
    limit = tree.args.get("limit")
    current = limit.expression if limit else None
    if not (isinstance(current, exp.Literal) and current.is_int and int(current.name) <= settings.sql_max_rows):
        tree = tree.limit(settings.sql_max_rows)
    params: dict[str, str] = {}

    def bind(node):
        if isinstance(node, exp.Literal) and node.is_string:
            key = f"p{len(params)}"
            params[key] = node.name
            return exp.Placeholder(this=key)
        return node

    return tree.transform(bind).sql(dialect="sqlite"), params


def _cell(value) -> str:
    if isinstance(value, float):
        value = round(value, 4)
        value = int(value) if value.is_integer() else value
    return "" if value is None else str(value).replace("|", "/")


async def run_sql(sql: str, available: list[dict]) -> dict:
    """Validate and execute a query. Returns one evidence item built from the actual rows."""
    by_name = {d["table"].lower(): d for d in available}
    safe, params = validate_sql(sql, set(by_name))
    columns, rows = await asyncio.to_thread(execute_read, safe, params)
    empty = not rows or all(v is None for r in rows for v in r)
    if len(set(columns)) != len(columns):
        raise ToolError("SQL failed: duplicate column names, give each output column a unique alias.")
    used = [t.name for t in sqlglot.parse_one(sql, read="sqlite").find_all(exp.Table) if t.name.lower() in by_name]
    used = list(dict.fromkeys(used))
    display = sqlglot.parse_one(sql, read="sqlite").sql(dialect="sqlite")
    files = ", ".join(dict.fromkeys(by_name[t.lower()]["filename"] for t in used))
    header = f"Query result ({len(rows)} row{'s' if len(rows) != 1 else ''}) from {files}\nSQL: {display}"
    table = "\n".join([" | ".join(columns)] + [" | ".join(_cell(v) for v in r) for r in rows])
    return {"source_type": "database", "source_name": ", ".join(used), "source_ref": display, "page_number": None,
            "text": f"{header}\n{table}", "retrieval_score": 0.0 if empty else 1.0, "empty": empty,
            "meta": {"columns": columns, "rows": rows, "row_count": len(rows), "files": files}}
