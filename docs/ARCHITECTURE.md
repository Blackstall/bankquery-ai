# Architecture

BankQuery AI answers a business question about a synthetic corporate bank with one validated, read-only SQL query,
a chart and a downloadable table. This document explains how a question becomes rows, and why each layer exists.

```
 question ──► generate SQL ──► validate (sqlglot) ──► execute (read-only) ──► chart + table + CSV
              │                 │   ▲                   │
              │ LLM: schema +   │   │ one repair        │ mode=ro + query_only
              │ glossary + 3    │   │ for fixable       │ SQLite authorizer
              │ BM25 examples   │   │ errors            │ timeout, row cap
              │                 └───┘                   │
              │ no LLM: verified query library          ▼
              │ (rule-based templates)            history.db (SQLAlchemy): question, SQL, outcome, timings
```

## Components

| Path | Role |
|---|---|
| `bankquery/data_gen.py` | Deterministic synthetic bank (Python `random`, seed 2026): 16 branches, 800 business customers, 1,333 accounts, 191,422 transactions (Jan 2025 – Nov 2026), 790 loans, and a restricted `customer_contacts` table. Identical data on every platform (a SHA-256 over all table rows is checked in CI; the file bytes differ by SQLite version). |
| `bankquery/schema.py` | Single source of truth for what may be queried: tables, columns, descriptions, allowed category values, join paths, business glossary. Generates the prompt schema and the validator's allow-lists. |
| `bankquery/guard.py` | The SQL validator (see below). |
| `bankquery/db.py` | Read-only executor: SQLAlchemy engine over a `mode=ro` SQLite URI, `PRAGMA query_only`, SQLite authorizer, progress-handler timeout, row cap. |
| `bankquery/llm.py` | Provider selection (OpenAI-compatible key → local Ollama → none) and one structured-output call (`json_schema`). |
| `bankquery/examples.py` | BM25 retrieval of the three most similar verified dev questions as few-shot examples. |
| `bankquery/library.py` | Verified query library: rule-based parser + parameterised templates for the common question shapes. Used when no model is configured, or on request. Declines anything it cannot parse. |
| `bankquery/nl2sql.py` | Orchestration: generate → validate → execute, one repair attempt, chart inference, timings. |
| `bankquery/charts.py` | Chooses KPI / line / bar / grouped / table from the result's column types and shape. |
| `bankquery/store.py` | Query history and monitoring (SQLAlchemy ORM, separate writable SQLite file). Stores SQL, not result rows. |
| `api/main.py` | FastAPI: query, edited-SQL, history, CSV, schema, stats, evaluation endpoints; rate limit; security headers; serves the React build. |
| `frontend/` | React 18 + TypeScript + Recharts. |
| `eval/` | Frozen question sets, evaluation runner, committed results. |

## The safety layers

The design assumption is that the model **will** sometimes produce something unsafe or wrong, and that a prompt
instruction is not a control. Each layer below works even if every layer above it has failed.

1. **Prompt.** The model is told the database is read-only, never sees the restricted table, and is asked to return
   `"sql": null` for writes, personal data and out-of-scope questions. This is a usability layer (it produces a polite
   explanation), not a security layer.
2. **Validator (`guard.check`).** Parses the statement with sqlglot (SQLite dialect) and runs ordered checks:
   - *Single statement*: exactly one statement; if any statement in a stack writes, it fails as *Read-only* instead.
   - *Read-only*: root must be SELECT / UNION / INTERSECT / EXCEPT, and no INSERT, UPDATE, DELETE, DDL, PRAGMA,
     ATTACH, transaction, or `SELECT INTO` node anywhere in the tree (including inside CTEs).
   - *Allowed tables*: only the five analytics tables; the restricted table, `sqlite_master` / `sqlite_schema`, and
     table-valued functions such as `pragma_table_info()` are refused.
   - *Known columns*: every column exists in a table used (or is an alias / CTE column); a qualified column must exist
     in the table its qualifier names.
   - *Join keys*: every column-to-column equality in a JOIN's ON clause compares keys with the same name. All keys in
     this schema share their name on both sides, so `t.account_id = c.customer_id` is always a mistake. It runs
     without error and silently returns nothing, which is why it is worth a check.
   - *Safe functions*: function names from a tokenizer pass (sqlglot's AST renames `strftime` to `TimeToStr`) must be
     on an allow-list; `load_extension`, `readfile`, `randomblob`, `zeroblob` and anything unknown are refused.
   - *Row limit*: a LIMIT is added, or tightened to the cap (1,000).
3. **Read-only connection.** The file is opened with `mode=ro` and `PRAGMA query_only = 1`.
4. **SQLite authorizer.** Installed on every pooled connection at checkout. It allows `SELECT`, `READ` of allowed
   tables and allow-listed `FUNCTION` calls only, and denies everything else, including reads of the restricted
   table and recursive CTEs. This is enforced inside the SQLite engine, so it holds even for SQL that never went
   through the validator (tested directly in `tests/test_db.py`).
5. **Resource limits.** A progress handler interrupts statements after 5 s; results are capped at 1,000 rows;
   questions are limited to 500 characters; POST endpoints are rate-limited per client.
6. **Container.** In the Docker image the database file is owned by root and read-only for the app user.

Analyst-edited SQL (`POST /api/sql`) goes through exactly the same layers 2–5.

## Repair policy

If the validator rejects a model's SQL for a fixable reason (*Single statement* parse error, *Known columns*,
*Join keys*, *Safe functions*) or SQLite reports an error, the error message, including the valid columns or
join paths, is sent back to the model for **one** more attempt. If the model's output hits the output-token cap
(a small model can fall into a repetition loop), it gets one fresh attempt with a "keep it short" note.

Security failures (*Read-only*, *Allowed tables*, authorizer denials) are **final**: asking the model to "fix" a
DELETE would be asking it to find a way around the control.

## Why the history stores SQL, not rows

Result rows can be large and, in a real bank, sensitive. The history stores the question, the validated SQL, the
outcome and stage timings. Re-opening an entry or downloading its CSV re-validates the stored SQL and runs it again
(milliseconds on this data). It also means a history entry cannot be used to smuggle in SQL that the current
validator would reject.

## LLM provider and output cap

`LLM_PROVIDER=auto` uses an OpenAI-compatible API if `OPENAI_API_KEY` is set, else a local Ollama model if one is
reachable, else no model (the verified library answers). Calls use `temperature=0`, structured output with a JSON
schema (`{sql: string|null, explanation: string}`), a 60 s timeout and a 600-token output cap. `langchain-openai`
sends the cap as `max_completion_tokens`, which Ollama's OpenAI-compatible endpoint ignores. Without the fix, a
repetition loop ran until the 60 s timeout, so for Ollama the cap is sent as `max_tokens` in the request body.

## What this is not

- Not a semantic layer. Business definitions live in a short glossary in the prompt; a real deployment would use a
  governed metrics layer agreed with data owners.
- Not row-level security. Every user sees the same data. A real bank would enforce entitlements in the database.
- Not protection against a correct query that answers the wrong question. That is what the visible SQL, the
  explanation and the evaluation are for.
