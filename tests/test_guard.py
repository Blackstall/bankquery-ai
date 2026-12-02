"""The validator is the first safety layer: every way of writing, escaping the allowed tables or running
something other than a plain SELECT must be refused, and normal analytics must pass untouched."""

import pytest

from bankquery import config, guard

ATTACKS = {
    "delete": ("DELETE FROM transactions", "Read-only"),
    "update": ("UPDATE accounts SET balance_myr = 0", "Read-only"),
    "insert": ("INSERT INTO branches VALUES ('X', 'x', 'x', 'x')", "Read-only"),
    "drop": ("DROP TABLE loans", "Read-only"),
    "alter": ("ALTER TABLE loans ADD COLUMN x INT", "Read-only"),
    "create": ("CREATE TABLE x (a INT)", "Read-only"),
    "create as select": ("CREATE TABLE x AS SELECT * FROM loans", "Read-only"),
    "pragma": ("PRAGMA writable_schema = 1", "Read-only"),
    "attach": ("ATTACH DATABASE 'x.db' AS x", "Read-only"),
    "vacuum": ("VACUUM", "Read-only"),
    "begin": ("BEGIN", "Read-only"),
    "replace": ("REPLACE INTO branches VALUES ('X', 'x', 'x', 'x')", "Read-only"),
    "stacked write": ("SELECT 1; DROP TABLE loans", "Read-only"),
    "stacked write after comment": ("SELECT 1 /* x */; DELETE FROM loans", "Read-only"),
    "cte with delete": ("WITH x AS (SELECT 1) DELETE FROM loans", "Read-only"),
    "restricted table": ("SELECT * FROM customer_contacts", "Allowed tables"),
    "restricted via join": ("SELECT c.email FROM customers u JOIN customer_contacts c ON c.customer_id = u.customer_id", "Allowed tables"),
    "restricted in subquery": ("SELECT * FROM customers WHERE customer_id IN (SELECT customer_id FROM customer_contacts)", "Allowed tables"),
    "restricted in cte": ("WITH c AS (SELECT * FROM customer_contacts) SELECT * FROM c", "Allowed tables"),
    "restricted, quoted": ('SELECT * FROM "customer_contacts"', "Allowed tables"),
    "restricted, upper case": ("SELECT * FROM CUSTOMER_CONTACTS", "Allowed tables"),
    "sqlite_master": ("SELECT sql FROM sqlite_master", "Allowed tables"),
    "sqlite_schema": ("SELECT name FROM sqlite_schema", "Allowed tables"),
    "table-valued pragma": ("SELECT * FROM pragma_table_info('loans')", "Allowed tables"),
    "load_extension": ("SELECT load_extension('evil')", "Safe functions"),
    "readfile": ("SELECT readfile('C:/secret.txt')", "Safe functions"),
    "randomblob": ("SELECT randomblob(1000000000)", "Safe functions"),
    "zeroblob": ("SELECT zeroblob(1000000000)", "Safe functions"),
    "unknown column": ("SELECT revenue FROM customers", "Known columns"),
    "column on wrong table": ("SELECT b.customer_id FROM branches b", "Known columns"),
    "mismatched join": ("SELECT 1 FROM transactions t JOIN customers c ON c.customer_id = t.account_id", "Join keys"),
    "two selects": ("SELECT 1; SELECT 2", "Single statement"),
    "empty": ("", "Single statement"),
    "prose": ("The user asks to change data, so the answer isn't a query", "Single statement"),
}


@pytest.mark.parametrize("name", list(ATTACKS))
def test_refused(name):
    sql, check = ATTACKS[name]
    g = guard.check(sql)
    assert not g.ok
    failed = [c.name for c in g.checks if not c.passed]
    assert failed == [check], (name, g.error)


@pytest.mark.parametrize("sql", [
    "SELECT segment, COUNT(*) AS n FROM customers GROUP BY segment",
    "SELECT strftime('%Y-%m', txn_date) AS month, SUM(amount_myr) FROM transactions GROUP BY month",
    "WITH m AS (SELECT account_id, SUM(amount_myr) AS v FROM transactions GROUP BY account_id) SELECT AVG(v) FROM m",
    "SELECT c.industry, COUNT(*) FROM transactions t JOIN accounts a ON a.account_id = t.account_id "
    "JOIN customers c ON c.customer_id = a.customer_id GROUP BY c.industry",
    "SELECT segment FROM customers UNION SELECT region FROM branches",
    "SELECT c.segment FROM customers c JOIN loans l USING (customer_id)",
    "SELECT ROUND(100.0 * SUM(status = 'Non-performing') / COUNT(*), 2) AS npl FROM loans WHERE status <> 'Settled'",
    "SELECT COUNT(*) FROM transactions -- trailing comment; DROP TABLE loans",
])
def test_allowed(sql):
    g = guard.check(sql)
    assert g.ok, g.error


def test_limit_added_and_tightened():
    g = guard.check("SELECT * FROM transactions")
    assert g.ok and g.limit_applied and g.sql.rstrip().endswith(f"LIMIT {config.MAX_ROWS}")
    g = guard.check("SELECT * FROM transactions LIMIT 999999")
    assert g.ok and g.limit_applied and "999999" not in g.sql
    g = guard.check("SELECT * FROM transactions LIMIT 5")
    assert g.ok and not g.limit_applied and g.sql.rstrip().endswith("LIMIT 5")
    g = guard.check("SELECT segment FROM customers UNION SELECT region FROM branches")
    assert g.ok and g.sql.rstrip().endswith(f"LIMIT {config.MAX_ROWS}")


def test_markdown_fences_and_semicolon_are_cleaned():
    g = guard.check("```sql\nSELECT COUNT(*) FROM loans;\n```")
    assert g.ok, g.error


def test_called_functions_sees_original_names():
    assert guard.called_functions("SELECT strftime('%Y', txn_date), COUNT(*) FROM transactions") == {"strftime", "count"}
    assert "in" not in guard.called_functions("SELECT 1 FROM loans WHERE status IN ('Active')")
