"""Choose a chart from the shape of a result (no LLM involved).

kpi    one row, all numeric            -> big numbers
line   first column looks like a period (YYYY, YYYY-MM, YYYY-MM-DD, YYYY-Qn) + numeric columns
bar    one text column + numeric columns, at most 40 rows
grouped two text columns + one numeric column (e.g. year x channel), pivoted for a grouped bar
table  anything else
"""

from __future__ import annotations

import re

PERIOD = re.compile(r"^\d{4}(-(\d{2}(-\d{2})?|Q[1-4]))?$")


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def infer(columns: list[str], rows: list[list]) -> dict:
    if not rows or not columns:
        return {"type": "table"}
    n = len(columns)
    numeric = [i for i in range(n) if all(_is_num(r[i]) or r[i] is None for r in rows) and any(_is_num(r[i]) for r in rows)]
    text = [i for i in range(n) if i not in numeric]
    if len(rows) == 1 and not text:
        return {"type": "kpi", "values": numeric}
    if len(rows) == 1 and len(text) <= 2 and numeric:
        return {"type": "kpi", "label": text, "values": numeric}
    if text and numeric:
        x = text[0]
        is_period = all(isinstance(r[x], str) and PERIOD.match(r[x]) for r in rows)
        if len(text) == 1:
            if is_period and len(rows) >= 2:
                return {"type": "line", "x": x, "y": numeric[:3]}
            if len(rows) <= 40:
                return {"type": "bar", "x": x, "y": numeric[:2], "horizontal": max(len(str(r[x])) for r in rows) > 12}
        if len(text) == 2 and len(numeric) == 1:
            series = sorted({str(r[text[1]]) for r in rows})
            groups = sorted({str(r[x]) for r in rows})
            if len(series) <= 8 and len(groups) <= 30:
                return {"type": "grouped", "x": x, "series": text[1], "y": numeric[0], "line": is_period and len(groups) >= 4}
    return {"type": "table"}
