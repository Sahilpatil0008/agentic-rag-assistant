import sqlite3

import pytest

from app.core.errors import ToolError, UnsafeQuery
from app.services.datasets import execute_read
from app.tools.database_query import load_datasets, run_sql, validate_sql

TABLES = {"sales_dataset", "customers"}


@pytest.mark.parametrize("sql", [
    "DROP TABLE customers", "DELETE FROM customers", "UPDATE customers SET name='x'",
    "INSERT INTO customers VALUES (1)", "SELECT 1; SELECT 2", "SELECT * FROM users", "SELECT * FROM sqlite_master",
    "SELECT * FROM main.customers", "PRAGMA table_info(customers)", "ATTACH 'x.db' AS y",
    "SELECT load_extension('x') FROM customers", "SELECT readfile('/etc/passwd') FROM customers",
    "WITH a AS (SELECT * FROM documents) SELECT * FROM a, customers", "SELECT 1", "not sql at all (",
    "SELECT * FROM customers WHERE name = ?", "CREATE TABLE x AS SELECT * FROM customers",
    "SELECT * FROM customers UNION SELECT * FROM users"])
def test_unsafe_sql_is_rejected(sql):
    with pytest.raises(UnsafeQuery):
        validate_sql(sql, TABLES)


def test_literals_are_bound_and_rows_capped():
    sql, params = validate_sql("SELECT * FROM customers WHERE name = 'x'' OR 1=1 --'", TABLES)
    assert params == {"p0": "x' OR 1=1 --"} and ":p0" in sql and "1=1" not in sql
    assert sql.endswith("LIMIT 50")
    assert validate_sql("SELECT * FROM customers LIMIT 5", TABLES)[0].endswith("LIMIT 5")
    assert validate_sql("SELECT * FROM customers LIMIT 99999", TABLES)[0].endswith("LIMIT 50")


def test_ctes_and_joins_are_allowed():
    validate_sql("WITH t AS (SELECT region, SUM(units) AS u FROM sales_dataset GROUP BY region) "
                 "SELECT * FROM t JOIN customers ON 1 = 1", TABLES)


@pytest.mark.parametrize("sql", [
    "DELETE FROM customers", "CREATE TABLE x (a)", "PRAGMA journal_mode=WAL", "ATTACH DATABASE ':memory:' AS z"])
async def test_connection_itself_is_read_only(samples, sql):
    """Even if validation were bypassed, the engine refuses."""
    with pytest.raises(ToolError):
        execute_read(sql)


async def test_runaway_query_is_interrupted(samples, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "sql_timeout_s", 0.2)
    with pytest.raises(ToolError, match="limit"):
        execute_read("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT COUNT(*) FROM c")


async def test_real_aggregate_over_pdf_table(samples):
    tables = await load_datasets()
    out = await run_sql("SELECT region, SUM(units) AS total FROM sales_dataset GROUP BY region ORDER BY total DESC", tables)
    assert out["meta"]["rows"][0] == ["South", 71] and sum(r[1] for r in out["meta"]["rows"]) == 239
    assert out["meta"]["files"] == "sales_dataset.pdf" and not out["empty"]


def test_sqlite_supports_the_authorizer():
    assert hasattr(sqlite3.Connection, "set_authorizer")
