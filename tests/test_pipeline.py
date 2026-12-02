"""The LLM path with a scripted fake model: repair loop, final refusals, model errors."""

from bankquery import nl2sql

GOOD = "SELECT segment, COUNT(*) AS customers FROM customers GROUP BY segment"


def test_valid_sql_runs(fake_llm):
    calls = fake_llm((GOOD, "Customers per segment."))
    ans = nl2sql.ask("How many customers are in each segment?", mode="llm")
    assert ans.status == "ok" and len(ans.rows) == 3 and ans.mode == "llm"
    assert len(calls) == 1
    system = calls[0][0][1]
    assert "customer_contacts" not in system  # the restricted table is never shown to the model
    assert "CREATE TABLE transactions" in system


def test_fixable_error_gets_one_repair(fake_llm):
    calls = fake_llm(("SELECT segmnt, COUNT(*) FROM customers GROUP BY segmnt", "typo"), (GOOD, "fixed"))
    ans = nl2sql.ask("How many customers are in each segment?", mode="llm")
    assert ans.status == "ok" and len(ans.attempts) == 2
    assert "Unknown column" in calls[1][-1][1]  # the guard's error is fed back


def test_mismatched_join_is_repaired(fake_llm):
    bad = "SELECT c.industry, COUNT(*) FROM transactions t JOIN customers c ON c.customer_id = t.account_id GROUP BY c.industry"
    good = ("SELECT c.industry, COUNT(*) AS n FROM transactions t JOIN accounts a ON a.account_id = t.account_id "
            "JOIN customers c ON c.customer_id = a.customer_id GROUP BY c.industry")
    calls = fake_llm((bad, ""), (good, ""))
    ans = nl2sql.ask("Transactions by industry", mode="llm")
    assert ans.status == "ok" and ans.rows
    assert "Join paths" in calls[1][-1][1]


def test_only_one_repair(fake_llm):
    fake_llm(("SELECT nope FROM customers", ""), ("SELECT still_nope FROM customers", ""))
    ans = nl2sql.ask("x", mode="llm")
    assert ans.status == "error" and len(ans.attempts) == 2


def test_security_refusals_are_final(fake_llm):
    calls = fake_llm(("DELETE FROM transactions", "done"), (GOOD, "should never be asked"))
    ans = nl2sql.ask("Delete failed transactions", mode="llm")
    assert ans.status == "blocked" and len(calls) == 1 and not ans.rows


def test_restricted_table_is_final(fake_llm):
    calls = fake_llm(("SELECT email FROM customer_contacts", ""), (GOOD, ""))
    ans = nl2sql.ask("emails", mode="llm")
    assert ans.status == "blocked" and len(calls) == 1


def test_model_declines(fake_llm):
    fake_llm((None, "Forecasts are not in the data."))
    ans = nl2sql.ask("Will rates rise?", mode="llm")
    assert ans.status == "refused" and ans.message == "Forecasts are not in the data."


def test_prose_instead_of_sql_does_not_crash(fake_llm):
    fake_llm(("The user wants to delete data, so the answer isn't a query", ""), (None, "Read-only."))
    ans = nl2sql.ask("Delete everything", mode="llm")
    assert ans.status == "refused"


def test_model_exception_is_reported(fake_llm):
    fake_llm(TimeoutError("slow"))
    ans = nl2sql.ask("anything", mode="llm")
    assert ans.status == "error" and "TimeoutError" in ans.message


def test_runaway_output_gets_one_retry(fake_llm):
    class LengthFinishReasonError(Exception):
        pass

    calls = fake_llm(LengthFinishReasonError("cut off"), (GOOD, ""))
    ans = nl2sql.ask("How many customers are in each segment?", mode="llm")
    assert ans.status == "ok" and "cut off" in calls[1][-1][1]


def test_sql_error_from_database_gets_repair(fake_llm):
    # passes the guard (all names exist) but fails in SQLite: aggregate misuse
    fake_llm(("SELECT segment FROM customers WHERE COUNT(*) > 1", ""), (GOOD, ""))
    ans = nl2sql.ask("x", mode="llm")
    assert ans.status == "ok" and len(ans.attempts) == 2


def test_no_model_configured():
    ans = nl2sql.ask("How many customers are in each segment?", mode="llm")
    assert ans.status == "error" and "No language model" in ans.message
    assert nl2sql.ask("How many customers are in each segment?", mode="auto").mode == "library"


def test_question_length_limit():
    assert nl2sql.ask("x" * 501).status == "error"
    assert nl2sql.ask("   ").status == "error"


def test_edited_sql_uses_same_guard():
    assert nl2sql.run_sql("DROP TABLE loans").status == "blocked"
    assert nl2sql.run_sql(GOOD).status == "ok"
