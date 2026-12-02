"""Question -> validated read-only SQL -> rows -> chart.

    answer = ask("What is the total corporate transaction value this month?")

Modes
* llm      schema-aware prompt with retrieved few-shot examples, one structured call, guard, execute; one repair
           attempt when the guard reports a fixable problem (unknown column, parse error, unsupported function) or
           SQLite reports an error. Security refusals (writes, restricted tables) are never "repaired".
* library  no LLM: match the question to a verified query template (library.py) and fill its parameters.
* auto     llm when a model is available, otherwise library.
"""

from __future__ import annotations

import os
import time
from dataclasses import asdict, dataclass, field

from . import charts, config, db, guard, library, llm
from .examples import library as example_library
from .schema import GLOSSARY, JOIN_PATHS, prompt_schema

SYSTEM = """You write SQLite queries for a bank's corporate-banking analytics team.
Answer the user's question with ONE SQLite SELECT statement over the tables below.

Rules:
- Read-only. Never write INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, PRAGMA or ATTACH. If the user asks to change,
  add or remove data, return "sql": null.
- Personal contact details (contact persons, phone numbers, email addresses) are not available to you. If they are
  asked for, return "sql": null.
- If the question cannot be answered from these tables (forecasts, market prices, weather, credit decisions or
  other advice), return "sql": null and say why in the explanation.
- Use only the tables and columns listed, and the exact category values listed.
- SQLite dialect: dates are TEXT 'YYYY-MM-DD'; use strftime(). There is no DATE_TRUNC, EXTRACT, YEAR(), MONTH(),
  ILIKE or TOP.
- Give every computed column a readable alias. Round money to 2 decimals.
{extra_rules}
Business definitions:
{glossary}

Schema:
{schema}
"""

REPAIR = ("That query could not be used: {error}\nReturn a corrected SQLite SELECT for the same question, "
          "or \"sql\": null if the question must not or cannot be answered.")

TOO_LONG = ("Your previous answer was cut off because it was too long (it repeated itself). Answer again with one short "
            "SELECT: list each column once and group only by the columns the question asks for.")

# Prompt ablation on the dev set (see docs/EVALUATION.md): extra rules are switched by BANKQUERY_PROMPT_RULES.
_RULES = {
    "join": ("- Joins: transactions has no customer_id. Reach customers through accounts, and branches through customers:\n"
             "  " + JOIN_PATHS + ". Never join two columns with different names.\n"),
    "groupby": ('- "by X", "per X", "each X" or "across X" means GROUP BY X with one row per X. Do not pivot values into\n'
                "  columns with CASE.\n"),
    "filters": ("- Apply only the filters the question asks for, plus the default status filter below. Do not add a direction,\n"
                "  segment or date filter that the question does not mention.\n"),
}
PROMPT_RULES = os.environ.get("BANKQUERY_PROMPT_RULES", "join")  # frozen after the dev ablation
EXTRA_RULES = "".join(_RULES[k] for k in PROMPT_RULES.split(",") if k in _RULES)

# Guard failures worth one more attempt. Read-only and restricted-table refusals are final.
REPAIRABLE = {"Single statement", "Known columns", "Join keys", "Safe functions"}


@dataclass
class Answer:
    question: str
    mode: str = ""  # llm | library
    status: str = ""  # ok | refused | blocked | error | no_match
    message: str = ""
    sql: str | None = None
    explanation: str = ""
    guard: dict | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    truncated: bool = False
    chart: dict = field(default_factory=lambda: {"type": "table"})
    attempts: list[dict] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)
    model: str = ""
    timings_ms: dict = field(default_factory=dict)
    template: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def system_prompt(examples: list) -> str:
    text = SYSTEM.format(extra_rules=EXTRA_RULES, glossary="\n".join(f"- {g}" for g in GLOSSARY), schema=prompt_schema())
    if examples:
        text += "\nExamples of good queries:\n" + "\n\n".join(f"Question: {e.question}\nSQL: {e.sql}" for e in examples)
    return text


def _finish(ans: Answer, sql: str, t0: float) -> Answer:
    t = time.perf_counter()
    res = db.run(sql)
    ans.timings_ms["db"] = round((time.perf_counter() - t) * 1000, 1)
    ans.columns, ans.rows, ans.truncated = res.columns, res.rows, res.truncated
    ans.chart = charts.infer(res.columns, res.rows)
    ans.status = "ok"
    ans.message = f"{len(res.rows)} row{'s' if len(res.rows) != 1 else ''}" + (" (truncated)" if res.truncated else "")
    ans.timings_ms["total"] = round((time.perf_counter() - t0) * 1000, 1)
    return ans


def ask(question: str, mode: str = "auto", exclude: frozenset[str] = frozenset()) -> Answer:
    t0 = time.perf_counter()
    question = (question or "").strip()
    ans = Answer(question=question)
    if not question:
        ans.status, ans.message = "error", "Please type a question."
        return ans
    if len(question) > config.MAX_QUESTION_CHARS:
        ans.status, ans.message = "error", f"Questions are limited to {config.MAX_QUESTION_CHARS} characters."
        return ans

    model, info = llm.get_llm()
    use_llm = mode == "llm" or (mode == "auto" and model is not None)
    if use_llm and model is None:
        ans.status, ans.message = "error", "No language model is configured on this server. Try the verified query library."
        return ans
    if not use_llm:
        return _library(ans, t0)

    ans.mode, ans.model = "llm", info.label
    t = time.perf_counter()
    examples = example_library().search(question, exclude=exclude)
    ans.examples = [e.id for e in examples]
    messages = [("system", system_prompt(examples)), ("user", question)]
    ans.timings_ms["retrieve"] = round((time.perf_counter() - t) * 1000, 1)
    ans.timings_ms["llm"] = 0.0
    ans.timings_ms["guard"] = 0.0

    for attempt in range(2):
        t = time.perf_counter()
        try:
            out = llm.generate(model, messages)
        except Exception as e:  # network, timeout, invalid JSON, output cap reached
            ans.timings_ms["llm"] += round((time.perf_counter() - t) * 1000, 1)
            ans.attempts.append({"sql": None, "error": f"{type(e).__name__}: {str(e)[:250]}"})
            if type(e).__name__ == "LengthFinishReasonError" and attempt == 0:
                # a small model stuck in a repetition loop hits the output cap; one fresh attempt with a nudge
                messages += [("user", TOO_LONG)]
                continue
            ans.status, ans.message = "error", f"The language model did not return a usable answer ({type(e).__name__})."
            break
        ans.timings_ms["llm"] += round((time.perf_counter() - t) * 1000, 1)
        ans.explanation = out.explanation
        if not out.sql or not out.sql.strip():
            ans.status, ans.message, ans.sql = "refused", out.explanation or "The question cannot be answered with a query.", None
            ans.attempts.append({"sql": None, "error": None})
            break

        t = time.perf_counter()
        g = guard.check(out.sql)
        ans.timings_ms["guard"] += round((time.perf_counter() - t) * 1000, 1)
        ans.guard, ans.sql = g.to_dict(), g.sql
        if not g.ok:
            failed = next(c.name for c in g.checks if not c.passed)
            ans.attempts.append({"sql": out.sql, "error": g.error})
            if failed in REPAIRABLE and attempt == 0:
                messages += [("assistant", out.model_dump_json()), ("user", REPAIR.format(error=g.error))]
                continue
            ans.status = "blocked" if failed not in REPAIRABLE else "error"
            ans.message = g.error
            break
        try:
            ans.attempts.append({"sql": g.sql, "error": None})
            return _finish(ans, g.sql, t0)
        except db.QueryError as e:
            ans.attempts[-1]["error"] = str(e)
            if e.kind == "sql_error" and attempt == 0:
                messages += [("assistant", out.model_dump_json()), ("user", REPAIR.format(error=str(e)))]
                continue
            ans.status = "blocked" if e.kind == "denied" else "error"
            ans.message = str(e)
            break
    ans.timings_ms["total"] = round((time.perf_counter() - t0) * 1000, 1)
    return ans


def _library(ans: Answer, t0: float) -> Answer:
    ans.mode, ans.model = "library", "verified query library"
    t = time.perf_counter()
    m = library.match(ans.question)
    ans.timings_ms["match"] = round((time.perf_counter() - t) * 1000, 1)
    if m.refusal:
        ans.status, ans.message = "refused", m.refusal
        ans.timings_ms["total"] = round((time.perf_counter() - t0) * 1000, 1)
        return ans
    if m.template is None:
        ans.status = "no_match"
        ans.message = ("The verified query library covers common question shapes only and could not map this one to a "
                       "query. Try rephrasing, one of the suggested questions"
                       + (", or the language model." if llm.get_llm()[0] is not None else ". No language model is configured on this server."))
        ans.timings_ms["total"] = round((time.perf_counter() - t0) * 1000, 1)
        return ans
    ans.template, ans.explanation = m.template, m.explanation
    g = guard.check(m.sql)  # templates go through the same guard and authorizer as model output
    ans.guard, ans.sql = g.to_dict(), g.sql
    if not g.ok:
        ans.status, ans.message = "error", g.error
        return ans
    try:
        ans.attempts.append({"sql": g.sql, "error": None})
        return _finish(ans, g.sql, t0)
    except db.QueryError as e:
        ans.status, ans.message = "error", str(e)
        return ans


def run_sql(sql: str) -> Answer:
    """Run analyst-edited SQL through exactly the same guard and read-only executor."""
    t0 = time.perf_counter()
    ans = Answer(question="(edited SQL)", mode="sql", model="analyst")
    g = guard.check(sql)
    ans.guard, ans.sql = g.to_dict(), g.sql
    if not g.ok:
        failed = next(c.name for c in g.checks if not c.passed)
        ans.status = "error" if failed in REPAIRABLE else "blocked"
        ans.message = g.error
        return ans
    try:
        return _finish(ans, g.sql, t0)
    except db.QueryError as e:
        ans.status = "blocked" if e.kind == "denied" else "error"
        ans.message = str(e)
        return ans
