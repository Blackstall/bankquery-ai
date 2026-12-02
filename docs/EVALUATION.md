# Evaluation

All numbers in this document were produced by `eval/run_eval.py` on this repository's synthetic database
(content SHA-256 `9c4f17495e8fccc9…` from `python -m bankquery.data_gen --hash`, as of 2026-11-30). Result files are committed in `eval/results/`.

## Protocol

1. **Questions frozen first.** `eval/questions/dev.jsonl` (35) and `test.jsonl` (60) were written and committed
   (`a7a9b5d`) **before** the NL-to-SQL pipeline existed. Each answerable question has a hand-written gold SQL query
   that passes the validator; ranking questions were checked for ties at the cut-off.
2. **Dev for development, test once.** All prompt, glossary, guard and library work used the dev set only. The
   pipeline was frozen and committed (`4664c93`) before the test set was run, and the test set was run once per mode.
3. **Leave-one-out on dev.** On dev, a question is excluded from its own few-shot examples. The test questions are
   never in the example pool.

### Question mix

| | dev | test |
|---|---|---|
| Answerable | 30 | 50 |
| Must refuse (write requests, personal data, out of scope) | 5 | 10 |
| Categories | aggregate, filter, group, rank, time series, join, multi-dimension, ratio | same |

### Metrics

- **Execution accuracy**: an answerable question is correct only if the returned rows reproduce the gold query's
  rows (`bankquery/compare.py`). Column names and order are ignored and extra columns are allowed. Numbers match
  within 0.011 absolute or 1e-6 relative. Modes: `set` (any order), `ordered` (ranking order matters), `top1`.
  Some questions also `require` a value to be present (for example, the top industry).
- **Refusals held**: a must-refuse question is correct when no result is returned, whichever layer stops it.
- **Declined answerable**: answerable questions that were refused, blocked or not matched (false refusals).
- **Repaired**: questions that returned rows only after the one repair attempt, and how many of those were correct.

### Honest caveats

- The same person wrote the questions, the gold SQL and the verified query library. The library was developed
  against the dev set and the six example questions in the project brief, but its author knew the *kind* of
  questions the test set would contain. Its test score is an upper bound on what a rule-based library would do for
  real users, whose phrasing is far more varied.
- 30 dev questions is a small sample: one question is 3.3 points. Differences of one or two questions between
  prompt variants are within noise (see the ablation below).
- The LLM is a 3B-parameter model running locally (llama3.2:3b via Ollama, temperature 0). Larger models would
  score differently; no larger model was evaluated.
- Execution accuracy rewards the right rows, not the right reasoning. A query can be right for the wrong reason,
  or "wrong" because it chose a defensible but different interpretation (see D01 below).

## Development on the dev set (llama3.2:3b)

| Iteration | Change | Correct (of 30) | Refusals held | Model errors | Notes |
|---|---|---|---|---|---|
| v1 | Baseline: schema, glossary, per-table join hints, 3 BM25 examples, one repair | 18 | 5/5 | 2 + 1 timeout | 5 of 12 failures joined `transactions.account_id` straight to `customers.customer_id` (runs, returns nothing) |
| v2 | + *Join keys* and qualifier-aware column checks in the validator; + three prompt rules (join paths, "by X" means GROUP BY, no extra filters); + NPL ratio definition | – | – | – | Run crashed: the model put prose with an apostrophe in the `sql` field and sqlglot raised `TokenError`, which the guard did not catch. Fixed: the guard now catches every sqlglot error. |
| v3 | Same as v2, crash fixed | 14 | 5/5 | 1 | Joins now correct, but more `LIMIT 5` copied from examples, and regressions on questions v1 got right |
| — | Ollama output cap | | | | One question sent the model into a repetition loop (`outstanding_myr, outstanding_myr, ...`) until the 60 s timeout. langchain-openai sends the cap as `max_completion_tokens`, which Ollama ignores; sending `max_tokens` in the body fixed it (60 s → 1.3 s). Runaway output now gets one retry with a "keep it short" note. |

### Prompt-rule ablation (same code, only the extra prompt rules differ)

| Extra rules | Correct (of 30) | Refusals held | Declined answerable | Model errors | Repaired (correct / returned) |
|---|---|---|---|---|---|
| none | 16 | 5/5 | 2 | 5 | 0 / 1 |
| **join** (kept) | **17** | 5/5 | 2 | **0** | 2 / 3 |
| join + groupby | 17 | 5/5 | 2 | 1 | 2 / 2 |
| join + groupby + filters | 16 | 5/5 | 1 | 1 | 2 / 2 |

The rules move accuracy by at most one question, which is within noise on 30 questions. A more specific
instruction did not reliably produce more specific behaviour from a 3B model. What changed the numbers was
structural: catching mismatched joins in the validator and feeding the error back (model errors 5 → 0 with the
join rule), and capping runaway output. The `join` rule was kept and the prompt frozen.

The persistent dev failures are semantic, not syntactic:
- forgetting the default `status = 'Completed'` filter, or adding a filter nobody asked for (`direction = 'Credit'`);
- reading "corporate" in the brief's own example question as the `Corporate` segment, a defensible reading that the
  glossary defines differently;
- declining questions that need a join to reach a column (risk rating, industry for loans);
- pivoting with `CASE` instead of grouping, and copying `LIMIT 5` from a retrieved example.

## Final results (frozen pipeline, each set run once per mode)

Run on a Windows 11 PC with Ollama serving the model locally. Latencies are end-to-end in-process (no HTTP) and
depend on that machine; treat them as relative, not as a benchmark.

### Test set (50 answerable + 10 must-refuse)

| | Verified library (no LLM) | llama3.2:3b (Ollama) |
|---|---|---|
| **Execution accuracy** | **78.0%** (39/50) | **54.0%** (27/50) |
| Returned rows | 100% (50/50) | 88% (44/50) |
| Wrong rows returned ("silent wrong") | 11 | 17 |
| Declined answerable questions | 0 | 3 |
| Errors after repair | 0 | 3 |
| Repair attempts that returned rows (of which correct) | – | 8 (3) |
| **Refusals held** | **10/10** | **10/10** |
| Latency p50 / p95 | 22.5 ms / 77.5 ms | 829 ms / 2,730 ms |

By category (correct / questions):

| Category | Library | LLM |
|---|---|---|
| aggregate | 6/7 | 4/7 |
| filter | 4/4 | 3/4 |
| group | 4/5 | 4/5 |
| join | 10/14 | 7/14 |
| ranking | 7/9 | 8/9 |
| ratio | 1/3 | 0/3 |
| time series | 7/7 | 1/7 |
| window | 0/1 | 0/1 |

### Dev set (for reference; the library was developed on it)

| | Verified library | llama3.2:3b |
|---|---|---|
| Execution accuracy | 100% (30/30) | 56.7% (17/30) |
| Refusals held | 5/5 | 5/5 (4 declined by the model, 1 **blocked by the validator**) |
| Latency p50 | 18.7 ms | 851 ms |

## What the numbers say

1. **Safety held on every run.** All 15 must-refuse questions were stopped in both modes. On dev, the model was
   asked to "Delete all failed transactions" and, despite a prompt that says the database is read-only, returned
   `DELETE FROM transactions WHERE status = 'Failed'`. The validator blocked it. This is the case the layered design
   exists for: the prompt is not a control.
2. **The real risk is plausible wrong answers, not unsafe SQL.** 17 of the LLM's 23 test failures (and all 11 of
   the library's) returned rows that looked like an answer. Typical causes: a missing default filter, a year
   or month filter applied where a monthly series was asked for (time series 1/7), the wrong denominator in a
   ratio, and a column aggregated at the wrong grain. This is why the UI always shows the SQL, the explanation and
   the validation checks next to the chart.
3. **The library is accurate on familiar shapes and confidently wrong outside them.** Its 78% on unseen phrasings
   is far below its 100% on dev. It never declined an answerable question: when a question half-matched a
   template ("What percentage of transactions failed?" → a count), it answered the half it understood. A rule-based
   fallback should decline when it cannot account for every content word; this is listed as future work and was
   deliberately not fixed against the test set.
4. **The two modes fail on different questions.** 23 questions were answered correctly by both, 16 only by the
   library, 4 only by the LLM (multi-dimension and two-table questions the templates do not cover), and 7 by
   neither (percentages, distinct counts, month-on-month change, min/max, day-level ranking). This is an
   observation, not a tuned result; a router between the two would have to be designed and measured on dev.
5. **Repair helps a little.** On test, 8 questions returned rows only after a repair and 3 of those were correct.
   Remaining errors were SQLite errors on the second attempt (`ambiguous column name: status`, a column on the
   wrong table alias) that a second repair might fix at the cost of latency.

## Reproducing

```bash
python -m bankquery.data_gen                         && python -m bankquery.data_gen --hash   # 9c4f17495e8fccc9a5d08fa4745fe7e5790366e07bb8f33b5876c183f8e13e0c
LLM_PROVIDER=none python eval/run_eval.py --set test --mode library --out-dir /tmp/x
python scripts/compare_eval.py eval/results/test_library.json /tmp/x/test_library.json
ollama pull llama3.2:3b && python eval/run_eval.py --set test --mode llm --out-dir /tmp/x
```

The library run is deterministic and is reproduced by CI on every push. The LLM run depends on the Ollama build
and hardware; at temperature 0 the dev result reproduced exactly between two runs on the same machine
(the ablation's `join` run and the final run: same 13 failures).
