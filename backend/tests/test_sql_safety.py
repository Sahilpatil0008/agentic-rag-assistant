import sqlite3

import pytest

from app.core.errors import ToolError, UnsafeQuery
from app.services.datasets import execute_read
from app.tools.database_query import keep_column_names, load_datasets, run_sql, validate_sql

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


@pytest.mark.parametrize("sql, expected", [
    ('SELECT c.region, c.customer_name AS "manager" FROM customers AS c ORDER BY "manager"',
     "SELECT c.region, c.customer_name FROM customers AS c ORDER BY c.customer_name"),
    ("SELECT region, SUM(units) AS total_units FROM sales_dataset GROUP BY region",
     "SELECT region, SUM(units) AS total_units FROM sales_dataset GROUP BY region"),
    ("SELECT customer_name AS customer FROM customers", "SELECT customer_name AS customer FROM customers"),
    ("SELECT c.region AS home, s.region AS sold FROM customers c JOIN sales_dataset s ON c.region = s.region",
     "SELECT c.region AS customers_region, s.region AS sales_dataset_region FROM customers AS c "
     "JOIN sales_dataset AS s ON c.region = s.region")])
def test_columns_keep_their_real_names(sql, expected):
    """A made-up column name must not reach the evidence, where it would read as a fact."""
    assert keep_column_names(sql) == expected


@pytest.mark.parametrize("sql", [
    "SELECT 'Globex' AS manager FROM customers",
    "WITH t AS (SELECT customer_name AS manager FROM customers) SELECT manager FROM t"])
def test_invented_values_and_hidden_renames_are_rejected(sql):
    with pytest.raises(UnsafeQuery):
        keep_column_names(sql)


async def test_renamed_column_shows_its_real_name_in_evidence(samples):
    item = await run_sql("SELECT customer_name AS manager FROM customers LIMIT 1", await load_datasets())
    assert item["meta"]["columns"] == ["customer_name"] and "manager" not in item["text"]


async def test_a_year_in_the_question_cannot_be_ignored(samples):
    data = await load_datasets()
    totals = "SELECT region, SUM(units) AS total FROM sales_dataset GROUP BY region ORDER BY total DESC LIMIT 1"
    with pytest.raises(ToolError, match="2023"):
        await run_sql(totals, data, "Which region sold the most units in 2023?")
    assert not (await run_sql(totals, data, "Which region sold the most units?"))["empty"]
    filtered = totals.replace("GROUP", "WHERE strftime('%Y', date) = '2023' GROUP")
    assert (await run_sql(filtered, data, "Which region sold the most units in 2023?"))["empty"]
    # A table without dates cannot be filtered by year.
    await run_sql("SELECT COUNT(*) AS n FROM customers", data, "How many customers are there in 2026?")


async def test_mixed_up_table_aliases_are_repaired(samples):
    item = await run_sql("SELECT p.product, SUM(s.units * pc.unit_price) AS revenue FROM sales_dataset s "
                         "JOIN product_catalog p ON s.product = p.product GROUP BY p.product "
                         "ORDER BY revenue DESC LIMIT 1", await load_datasets())
    assert item["meta"]["rows"][0][0] == "Laptop"


@pytest.mark.parametrize("sql", [
    "SELECT c.region, SUM(s.units) AS total FROM customers c JOIN sales_dataset s ON c.region = s.region "
    "GROUP BY c.region ORDER BY total DESC LIMIT 1",
    "SELECT SUM(units) AS total FROM sales_dataset JOIN customers USING (region)",
    "SELECT COUNT(*) AS n FROM sales_dataset s, customers c WHERE s.region = c.region",
    "SELECT SUM(s.units) AS total FROM sales_dataset s CROSS JOIN customers c",
])
async def test_totals_over_repeated_rows_are_rejected(samples, sql):
    with pytest.raises(ToolError, match="more than once"):
        await run_sql(sql, await load_datasets())


@pytest.mark.parametrize("sql", [
    "SELECT p.category, SUM(s.units * p.unit_price) AS revenue FROM sales_dataset s "
    "JOIN product_catalog p ON s.product = p.product GROUP BY p.category",
    "SELECT p.supplier, COUNT(*) AS n FROM sales_dataset s JOIN product_catalog p ON s.product = p.product "
    "GROUP BY p.supplier",
    "SELECT COUNT(DISTINCT c.customer_name) AS n FROM customers c JOIN sales_dataset s ON c.region = s.region",
    "SELECT SUM(units) AS total FROM sales_dataset WHERE region IN (SELECT region FROM customers "
    "WHERE segment = 'SMB')",
    "SELECT c.customer_name, s.units FROM customers c JOIN sales_dataset s ON c.region = s.region",
])
async def test_totals_over_a_safe_join_are_allowed(samples, sql):
    assert not (await run_sql(sql, await load_datasets()))["empty"]
