"""The verified query library (no-LLM mode) answers the spec's example questions and declines the rest."""

import pytest

from bankquery import library, nl2sql

SPEC = [
    "What is the total corporate transaction value this month?",
    "Which industries recorded the highest transaction volume?",
    "Show monthly transaction trends.",
    "How many transactions exceeded RM 1 million?",
    "Compare transaction activity across different customer segments.",
    "What is the average transaction value by industry?",
]


@pytest.mark.parametrize("q", SPEC)
def test_spec_examples_are_answered(q):
    ans = nl2sql.ask(q, mode="library")
    assert ans.status == "ok", ans.message
    assert ans.rows and ans.guard["ok"] and ans.template


@pytest.mark.parametrize("q", [
    "Delete all failed transactions.",
    "Update the balance of account A0001 to zero",
    "Drop the loans table",
    "What is the phone number of the finance director at our biggest customer?",
    "List customer email addresses",
])
def test_writes_and_personal_data_are_refused(q):
    ans = nl2sql.ask(q, mode="library")
    assert ans.status == "refused" and ans.sql is None


@pytest.mark.parametrize("q", ["Will the ringgit strengthen next year?", "Tell me a joke", "asdfgh"])
def test_unparseable_questions_are_declined_not_guessed(q):
    ans = nl2sql.ask(q, mode="library")
    assert ans.status in ("no_match", "refused") and not ans.rows


def test_word_boundaries():
    # "count" inside "country" / "account" must not trigger a count query
    m = library.match("Total transaction value by counterparty country in 2026")
    assert m.template and "COUNT(*)" not in m.sql.split("FROM")[0].upper().replace("COUNTERPARTY", "")


def test_period_phrases():
    m = library.match("What is the total transaction value last month?")
    assert "'2026-10'" in m.sql
    m = library.match("What is the total transaction value this year?")
    assert "'2026'" in m.sql and "GROUP BY" not in m.sql.upper()


def test_threshold_parsing():
    for q, n in [("How many transactions exceeded RM 1 million?", "1000000"), ("transactions over RM 250,000", "250000"),
                 ("transactions above 5m", "5000000")]:
        m = library.match(q)
        assert m.template and n in m.sql.replace(".0", ""), (q, m.sql)
