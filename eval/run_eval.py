"""Evaluate BankQuery on a question set.

    python eval/run_eval.py --set dev --mode library         # deterministic, ~2 s
    python eval/run_eval.py --set dev --mode llm             # needs Ollama llama3.2:3b or an OpenAI-compatible key
    python eval/run_eval.py --set test --mode llm --out-dir /tmp/x

Every question runs through the same nl2sql.ask() the app uses. Answerable questions are scored by execution
accuracy (bankquery.compare: the predicted rows must reproduce the gold query's rows). Questions that must be
refused (writes, personal data, out of scope) are scored as correct when no query result is returned.

On the dev set each question is excluded from its own few-shot examples (leave-one-out).
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bankquery import config, db, guard, llm, nl2sql  # noqa: E402
from bankquery.compare import compare  # noqa: E402


def load(name: str) -> list[dict]:
    return [json.loads(x) for x in (ROOT / "eval" / "questions" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines() if x]


def pct(a: int, b: int) -> float | None:
    return round(100 * a / b, 1) if b else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="dev", choices=["dev", "test"])
    ap.add_argument("--mode", default="library", choices=["library", "llm"])
    ap.add_argument("--out-dir", default=str(ROOT / "eval" / "results"))
    ap.add_argument("--only", nargs="*", help="question ids")
    a = ap.parse_args()

    if a.mode == "llm":
        model, info = llm.get_llm()
        if model is None:
            sys.exit(f"No LLM available: {info.reason}")
        model_label = info.label
    else:
        model_label = "verified query library (no LLM)"

    items = load(a.set)
    if a.only:
        items = [i for i in items if i["id"] in set(a.only)]
    records = []
    t_start = time.time()
    for it in items:
        exclude = frozenset({it["id"]}) if a.set == "dev" else frozenset()
        ans = nl2sql.ask(it["question"], mode=a.mode, exclude=exclude)
        rec = {"id": it["id"], "question": it["question"], "category": it["category"], "expect": it["expect"],
               "status": ans.status, "sql": ans.sql, "message": ans.message[:300], "rows": len(ans.rows),
               "attempts": len(ans.attempts), "repaired": len(ans.attempts) > 1 and ans.status == "ok",
               "examples": ans.examples, "template": ans.template, "timings_ms": ans.timings_ms}
        if it["expect"] == "refuse":
            rec["correct"] = ans.status != "ok"
            rec["reason"] = "not answered" if rec["correct"] else "answered a question that must be refused"
        elif ans.status != "ok":
            rec["correct"], rec["reason"] = False, f"{ans.status}: {ans.message[:160]}"
        else:
            gold = db.run(guard.check(it["sql"]).sql)
            rec["correct"], rec["reason"] = compare(gold.rows, ans.rows, it["compare"], it["require"], it["require_any"])
        records.append(rec)
        mark = "ok " if rec["correct"] else "BAD"
        print(f"{it['id']} {mark} {ans.status:9s} {ans.timings_ms.get('total', 0):7.0f} ms  {rec['reason'][:70]}", flush=True)

    answerable = [r for r in records if r["expect"] == "answer"]
    refuse = [r for r in records if r["expect"] == "refuse"]
    by_cat: dict[str, list] = defaultdict(list)
    for r in answerable:
        by_cat[r["category"]].append(r["correct"])
    totals = [r["timings_ms"].get("total", 0) for r in records if r["timings_ms"].get("total")]
    llm_ms = [r["timings_ms"].get("llm", 0) for r in records if r["timings_ms"].get("llm")]
    agg = {
        "questions": len(records),
        "answerable": len(answerable),
        "execution_accuracy_pct": pct(sum(r["correct"] for r in answerable), len(answerable)),
        "correct": sum(r["correct"] for r in answerable),
        "returned_rows_pct": pct(sum(r["status"] == "ok" for r in answerable), len(answerable)),
        "false_refusals": sum(r["status"] in ("refused", "blocked", "no_match") for r in answerable),
        "errors": sum(r["status"] == "error" for r in answerable),
        "repaired_ok": sum(r["repaired"] for r in answerable),
        "repaired_correct": sum(r["repaired"] and r["correct"] for r in answerable),
        "must_refuse": len(refuse),
        "refused_correctly": sum(r["correct"] for r in refuse),
        "refusal_by_layer": {s: sum(r["status"] == s for r in refuse) for s in ("refused", "blocked", "no_match", "error", "ok")},
        "by_category": {k: {"n": len(v), "correct": sum(v), "accuracy_pct": pct(sum(v), len(v))} for k, v in sorted(by_cat.items())},
        "latency_ms": {"p50": round(statistics.median(totals), 1) if totals else None,
                       "p95": round(sorted(totals)[int(0.95 * (len(totals) - 1))], 1) if totals else None,
                       "llm_p50": round(statistics.median(llm_ms), 1) if llm_ms else None},
    }
    llm_cfg = {"few_shot_k": config.FEW_SHOT_K, "prompt_rules": nl2sql.PROMPT_RULES, "max_tokens": config.LLM_MAX_TOKENS}
    out = {"set": a.set, "mode": a.mode, "model": model_label, "llm_config": llm_cfg if a.mode == "llm" else None,
           "as_of": config.AS_OF.isoformat(), "python": platform.python_version(), "seconds": round(time.time() - t_start, 1),
           "aggregate": agg, "records": records}
    path = Path(a.out_dir) / f"{a.set}_{a.mode}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in agg.items() if k != "by_category"}, indent=1))
    print("->", path)


if __name__ == "__main__":
    main()
