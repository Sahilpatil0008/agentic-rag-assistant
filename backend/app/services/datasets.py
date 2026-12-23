"""Structured dataset store.

Tables live in their own SQLite file, separate from application data. The research agent only ever opens that
file read-only, with an engine-level authorizer that rejects anything except reading rows.
"""
import re
import sqlite3
import threading
import time
from datetime import datetime

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.errors import ToolError
from app.ingestion.extract import Table

_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%b %d, %Y", "%Y-%m-%d %H:%M:%S")
_write_lock = threading.Lock()


def slug(name: str, fallback: str = "data") -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or fallback
    return (f"t_{s}" if s[0].isdigit() else s)[:50]


def _number(value: str) -> float | None:
    v = re.sub(r"^[$€£₹]\s?", "", value.strip())
    percent = v.endswith("%")
    v = v.rstrip("%").strip()
    if re.fullmatch(r"-?\d{1,3}(,\d{2,3})+(\.\d+)?", v):
        v = v.replace(",", "")
    if not re.fullmatch(r"-?\d+(\.\d+)?", v) or (len(v) > 1 and v[0] == "0" and v[1] != "." and not percent):
        return None  # leading zeros mark identifiers, not numbers
    return float(v)


def _infer(values: list[str]):
    """Pick one column type and a converter for it."""
    present = [v for v in values if v]
    if present and all(_number(v) is not None for v in present):
        if all(float(_number(v)).is_integer() and "." not in v for v in present):
            return "INTEGER", lambda v: int(_number(v)) if v else None
        return "REAL", lambda v: _number(v) if v else None
    for fmt in _DATE_FORMATS:
        try:
            for v in present:
                datetime.strptime(v, fmt)
        except ValueError:
            continue
        if present:
            out = "%Y-%m-%d %H:%M:%S" if "%H" in fmt else "%Y-%m-%d"
            return "DATE", lambda v, f=fmt, o=out: datetime.strptime(v, f).strftime(o) if v else None
    return "TEXT", lambda v: v or None


def create_table(base_name: str, table: Table) -> dict:
    """Load a table with inferred types. Returns its name, columns and row count."""
    names: list[str] = []
    for i, h in enumerate(table.header):
        name = slug(h, f"column_{i + 1}")
        while name in names:
            name = f"{name}_{i + 1}"
        names.append(name)
    rows = [(r + [""] * len(names))[:len(names)] for r in table.rows]
    typed = [_infer([r[i] for r in rows]) for i in range(len(names))]
    with _write_lock, sqlite3.connect(settings.datasets_path) as conn:
        conn.execute("PRAGMA journal_mode=DELETE")
        existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        table_name, n = slug(base_name), 2
        while table_name in existing:
            table_name, n = f"{slug(base_name)}_{n}", n + 1
        cols = ", ".join(f'"{c}" {t}' for c, (t, _) in zip(names, typed, strict=True))
        conn.execute(f'CREATE TABLE "{table_name}" ({cols})')
        conn.executemany(f'INSERT INTO "{table_name}" VALUES ({",".join("?" * len(names))})',
                         [[conv(v) for v, (_, conv) in zip(r, typed, strict=True)] for r in rows])
        columns = []
        for c, (t, _) in zip(names, typed, strict=True):
            info: dict = {"name": c, "type": t}
            distinct = [r[0] for r in conn.execute(
                f'SELECT DISTINCT "{c}" FROM "{table_name}" WHERE "{c}" IS NOT NULL LIMIT 41')]
            if t == "TEXT" and len(distinct) <= 40:
                info["values"] = [str(v)[:40] for v in distinct]
            elif t != "TEXT" and distinct:
                info["min"], info["max"] = conn.execute(
                    f'SELECT MIN("{c}"), MAX("{c}") FROM "{table_name}"').fetchone()
            else:
                info["examples"] = [str(v)[:40] for v in distinct[:3]]
            present = [r[len(columns)] for r in rows if r[len(columns)]]
            if t != "TEXT" and present and all(v.endswith("%") for v in present):
                info["unit"] = "percent"
            columns.append(info)
    conn.close()
    return {"table_name": table_name, "columns": columns, "row_count": len(rows)}


def drop_table(table_name: str) -> None:
    with _write_lock:
        conn = sqlite3.connect(settings.datasets_path)
        with conn:
            conn.execute(f'DROP TABLE IF EXISTS "{slug(table_name)}"')
        conn.close()


def _authorizer(action, _arg1, arg2, _db, _trigger):
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() not in ("load_extension", "writefile", "readfile"):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _connect_read_only() -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{settings.datasets_path}?mode=ro", uri=True, check_same_thread=False)
    deadline = time.monotonic() + settings.sql_timeout_s
    conn.set_progress_handler(lambda: time.monotonic() > deadline, 1000)
    return conn


_read_engine = create_engine("sqlite://", creator=_connect_read_only, poolclass=NullPool)


def execute_read(sql: str, params: dict | None = None) -> tuple[list[str], list[list]]:
    """Run a statement on the read-only connection."""
    try:
        with _read_engine.connect() as conn:
            # Armed after SQLAlchemy's own connection setup, before any generated SQL runs.
            conn.connection.dbapi_connection.set_authorizer(_authorizer)
            result = conn.execute(text(sql), params or {})
            return list(result.keys()), [list(r) for r in result.fetchmany(settings.sql_max_rows)]
    except Exception as exc:
        reason = str(getattr(exc, "orig", exc))
        if "interrupted" in reason:
            reason = f"query exceeded the {settings.sql_timeout_s:g}s limit"
        raise ToolError(f"SQL failed: {reason}") from exc


def preview(table_name: str, limit: int = 20) -> dict:
    columns, rows = execute_read(f'SELECT * FROM "{slug(table_name)}" LIMIT {int(limit)}')
    return {"columns": columns, "rows": rows}
