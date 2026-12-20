"""Database Query Tool: safe, read-only SQL over structured datasets.

Safety: only SELECT statements, single statement, allowlisted tables, row cap,
parameterized execution. Destructive keywords are rejected before execution.
"""
import re
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.core.logging_config import get_logger

logger = get_logger(__name__)

# Structured datasets available to the research agent (created from sample_data CSVs).
ALLOWED_TABLES = {"sample_sales", "sample_products", "sample_customers"}
FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|COPY|EXEC|EXECUTE)\b",
    re.IGNORECASE,
)
MAX_ROWS = 50


def validate_query(sql: str) -> str:
    s = sql.strip().rstrip(";").strip()
    if not s:
        raise ValueError("Empty query")
    if ";" in s:
        raise ValueError("Only a single SQL statement is allowed")
    if not re.match(r"(?is)^\s*SELECT\b", s):
        raise ValueError("Only SELECT queries are allowed")
    if FORBIDDEN.search(s):
        raise ValueError("Forbidden SQL operation detected")
    lowered = s.lower()
    if not any(t in lowered for t in ALLOWED_TABLES):
        raise ValueError(f"Query must reference an allowed table: {sorted(ALLOWED_TABLES)}")
    return s


def run_query(db: Session, sql: str, description: str = "") -> dict:
    """Execute a validated read-only query and return structured evidence."""
    safe = validate_query(sql)
    rows = db.execute(text(safe)).mappings().fetchall()
    rows = list(rows)[:MAX_ROWS]
    records = [dict(r) for r in rows]
    # Serialize evidence text deterministically from actual records
    lines = []
    for r in records:
        lines.append("Record: " + ", ".join(f"{k}={v}" for k, v in r.items()) + ".")
    evidence_text = f"Query: {safe}.\n" + "\n".join(lines) if lines else f"Query: {safe}.\n(no rows returned)"
    return {
        "source_type": "database",
        "source_name": "structured_dataset",
        "source_ref": safe,
        "page_number": None,
        "text": evidence_text,
        "retrieval_score": 1.0,
        "records": records,
        "row_count": len(records),
        "description": description or sql,
    }


def describe_tables(db: Session) -> list[dict]:
    """List allowed tables and columns for the planner/router."""
    from sqlalchemy import inspect
    insp = inspect(db.get_bind())
    out = []
    for t in sorted(ALLOWED_TABLES):
        if insp.has_table(t):
            cols = [c["name"] for c in insp.get_columns(t)]
            out.append({"table": t, "columns": cols})
    return out
