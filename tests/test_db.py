"""Second and third safety layers: even SQL that never went through the validator cannot write, read the
restricted table or call dangerous functions, because the connection is read-only and SQLite's authorizer
denies it inside the engine."""

import pytest

from bankquery import db


@pytest.mark.parametrize("sql", [
    "DELETE FROM transactions",
    "UPDATE accounts SET balance_myr = 0",
    "DROP TABLE loans",
    "CREATE TABLE x (a INT)",
    "INSERT INTO branches VALUES ('X', 'x', 'x', 'x')",
    "ATTACH DATABASE ':memory:' AS x",
    "PRAGMA query_only = 0",
    "SELECT * FROM customer_contacts",
    "SELECT email FROM customer_contacts",
    "SELECT * FROM sqlite_master",
    "SELECT load_extension('x')",
    "SELECT randomblob(10)",
])
def test_unvalidated_sql_is_denied_by_the_database(sql):
    with pytest.raises(db.QueryError) as e:
        db.run(sql)
    assert e.value.kind in ("denied", "sql_error")


def test_plain_select_runs():
    res = db.run("SELECT segment, COUNT(*) AS n FROM customers GROUP BY segment ORDER BY segment")
    assert res.columns == ["segment", "n"]
    assert sum(r[1] for r in res.rows) == 800


def test_row_cap_truncates():
    res = db.run("SELECT txn_id FROM transactions", max_rows=50)
    assert len(res.rows) == 50 and res.truncated


def test_timeout_interrupts_long_queries():
    sql = "SELECT COUNT(*) FROM transactions a, transactions b"  # 3.7e10 row pairs
    with pytest.raises(db.QueryError) as e:
        db.run(sql, timeout_s=0.3)
    assert e.value.kind == "timeout"


def test_write_does_not_change_data():
    before = db.run("SELECT COUNT(*) FROM transactions").rows[0][0]
    with pytest.raises(db.QueryError):
        db.run("DELETE FROM transactions")
    assert db.run("SELECT COUNT(*) FROM transactions").rows[0][0] == before


def test_recursive_cte_is_denied():
    # unbounded recursion is another way to burn CPU; the authorizer does not allow it at all
    with pytest.raises(db.QueryError) as e:
        db.run("WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM r) SELECT COUNT(*) FROM r")
    assert e.value.kind == "denied"
