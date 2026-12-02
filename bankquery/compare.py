"""Execution-accuracy scoring: does a predicted result answer the question the same way as the gold query?

Column names and column order are ignored, and extra predicted columns are allowed: each required gold column must
be reproduced by some predicted column, and the rows projected onto those columns must match.

* set      same rows in any order (a multiset of tuples)
* ordered  same rows in the same order
* top1     only the first row's required values must match (questions such as "which state has the most ...")

Numbers match within 0.011 absolute or 1e-6 relative (so a value rounded to 2 decimals matches the unrounded one);
text matches case-insensitively after trimming.
"""

from __future__ import annotations

import math


def _num(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


def same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    x, y = _num(a), _num(b)
    if x is not None and y is not None:
        return math.isclose(x, y, rel_tol=1e-6, abs_tol=0.011)
    if x is not None or y is not None:
        return False
    return str(a).strip().lower() == str(b).strip().lower()


def _key(v):
    n = _num(v)
    return (0, n, "") if n is not None else (1, 0.0, "" if v is None else str(v).strip().lower())


def _col_equal(g: list, p: list, ordered: bool) -> bool:
    if len(g) != len(p):
        return False
    if not ordered:
        g, p = sorted(g, key=_key), sorted(p, key=_key)
    return all(same(a, b) for a, b in zip(g, p, strict=True))


def _rows_equal(g: list[tuple], p: list[tuple], ordered: bool) -> bool:
    if len(g) != len(p):
        return False
    if not ordered:
        g = sorted(g, key=lambda r: [_key(v) for v in r])
        p = sorted(p, key=lambda r: [_key(v) for v in r])
    return all(all(same(a, b) for a, b in zip(r, s, strict=True)) for r, s in zip(g, p, strict=True))


def compare(gold_rows: list[list], pred_rows: list[list], mode: str = "set",
            require: list[int] | None = None, require_any: list[int] | None = None) -> tuple[bool, str]:
    if not gold_rows:
        return (not pred_rows, "both empty" if not pred_rows else "gold is empty")
    if not pred_rows:
        return False, "no rows returned"
    ncols = len(gold_rows[0])
    must = list(range(ncols)) if require is None else list(require)
    optional = [i for i in (require_any or []) if i not in must]
    pcols = len(pred_rows[0])

    if mode == "top1":
        first = pred_rows[0]
        for j in must:
            if not any(same(gold_rows[0][j], first[k]) for k in range(pcols)):
                return False, f"first row lacks {gold_rows[0][j]!r}"
        return True, "top row matches"

    if len(pred_rows) != len(gold_rows):
        return False, f"{len(pred_rows)} rows, expected {len(gold_rows)}"
    ordered = mode == "ordered"
    gcol = [[r[j] for r in gold_rows] for j in range(ncols)]
    pcol = [[r[k] for r in pred_rows] for k in range(pcols)]
    mapping: dict[int, int] = {}
    for j in must + optional:
        cand = next((k for k in range(pcols) if k not in mapping.values() and _col_equal(gcol[j], pcol[k], ordered)), None)
        if cand is None:
            if j in must:
                return False, f"no column matches gold column {j + 1}"
            continue
        mapping[j] = cand
    if optional and not any(j in mapping for j in optional):
        return False, "none of the alternative measures matches"
    cols = sorted(mapping)
    g = [tuple(r[j] for j in cols) for r in gold_rows]
    p = [tuple(r[mapping[j]] for j in cols) for r in pred_rows]
    if not _rows_equal(g, p, ordered):
        return False, "columns match individually but rows are paired differently"
    return True, "match"
