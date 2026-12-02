"""CI check: a fresh library-mode evaluation must reproduce the committed results exactly.

The data generator uses only Python's `random`, and the library mode has no model, so every answer is deterministic.

    python scripts/compare_eval.py eval/results/test_library.json /tmp/fresh/test_library.json
"""

import json
import sys
from pathlib import Path


def main(committed: str, fresh: str) -> None:
    a = json.loads(Path(committed).read_text(encoding="utf-8"))
    b = json.loads(Path(fresh).read_text(encoding="utf-8"))
    ok = True
    for k in ("execution_accuracy_pct", "correct", "false_refusals", "errors", "refused_correctly"):
        same = a["aggregate"][k] == b["aggregate"][k]
        ok &= same
        print(f"{'ok ' if same else 'XX '}{k}: committed {a['aggregate'][k]} fresh {b['aggregate'][k]}")
    ra = {r["id"]: (r["status"], r["correct"], r["sql"]) for r in a["records"]}
    rb = {r["id"]: (r["status"], r["correct"], r["sql"]) for r in b["records"]}
    diff = sorted(k for k in ra if ra[k] != rb.get(k))
    if diff:
        ok = False
        print("questions that differ:", diff)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
