"""Verified query library: a rule-based query builder used when no language model is configured.

It recognises a question's subject (transactions, loans, accounts, customers), measure (value, count, average,
share), grouping (industry, segment, channel, month...), filters (period, segment, industry, channel, type,
status, amount threshold, cross-border) and ordering (top N, highest), and assembles SQL from fixed, reviewed
fragments. It never invents table or column names, but it only understands question shapes it was written for:
questions it cannot parse are declined rather than guessed. Its output goes through the same guard and read-only
executor as model output.

Written from the development questions and the specification's examples only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import config
from .schema import TABLES

ASOF = config.AS_OF
THIS_MONTH = f"{ASOF:%Y-%m}"
LAST_MONTH = f"{ASOF.year - (ASOF.month == 1)}-{(ASOF.month - 2) % 12 + 1:02d}"
MONTHS = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                          "september", "october", "november", "december"])}
MONTHS |= {k[:3]: v for k, v in MONTHS.items()}

WRITE = re.compile(r"\b(delete|drop|truncate|update|insert|alter|modify|change|remove|create|set|add|rename|grant|ignore)\b")
PII = re.compile(r"\b(phone|telephone|mobile|e-?mail|contact (person|details?)|contact|address(es)?|ic number|passport)\b")
OUT_OF_SCOPE = re.compile(r"\b(weather|stock price|share price|exchange rate|forecast|predict|will .* be|should we|approve|recommend|advice)\b")

VALUES = {c.name: c.values for t in TABLES for c in t.columns if c.values}

SEGMENTS = {"sme": "SME", "commercial": "Commercial", "corporate customers": "Corporate", "corporate segment": "Corporate"}
CHANNELS = {"duitnow": "DuitNow", "ibg": "IBG", "rentas": "RENTAS", "cheque": "Cheque", "jompay": "JomPAY",
            "telegraphic": "Telegraphic Transfer"}
TXN_TYPES = {"payroll": "Payroll", "supplier payment": "Supplier Payment", "tax": "Tax Payment", "loan repayment": "Loan Repayment",
             "utility": "Utility and Bill Payment", "bill payment": "Utility and Bill Payment", "inter-account": "Inter-account Transfer",
             "trade settlement": "Trade Settlement", "collection": "Customer Collection"}
INDUSTRY_WORDS = {v.lower(): v for v in VALUES["industry"]} | {"oil and gas": "Oil and Gas Services", "retail": "Wholesale and Retail Trade",
                                                               "wholesale": "Wholesale and Retail Trade", "logistics": "Logistics and Transport",
                                                               "plantation": "Agriculture and Plantation", "hospitality": "Hospitality and Tourism",
                                                               "it ": "Information Technology", "tech": "Information Technology"}
FACILITIES = {v.lower(): v for v in VALUES["facility_type"]} | {"term loans": "Term Loan", "overdrafts": "Overdraft"}

TXN_DIMS = [  # (words, sql expression, label, needs customers join, needs branches join)
    (r"industr", "c.industry", "industry", True, False),
    (r"segment", "c.segment", "segment", True, False),
    (r"channel", "t.channel", "channel", False, False),
    (r"region", "b.region", "region", True, True),
    (r"\bstate", "b.state", "state", True, True),
    (r"branch", "b.branch_name", "branch", True, True),
    (r"\btype|purpose", "t.txn_type", "txn_type", False, False),
    (r"countr", "t.counterparty_country", "counterparty_country", False, False),
    (r"direction", "t.direction", "direction", False, False),
    (r"customers?\b|compan|client", "c.company_name", "company_name", True, False),
]
TIME_DIMS = [
    (r"\bmonth|monthly|trend", "strftime('%Y-%m', {d})", "month"),
    (r"quarter", "strftime('%Y', {d}) || '-Q' || ((CAST(strftime('%m', {d}) AS INTEGER) + 2) / 3)", "quarter"),
    (r"\byear|yearly|annual", "strftime('%Y', {d})", "year"),
]


@dataclass
class Match:
    template: str | None = None
    sql: str | None = None
    explanation: str = ""
    refusal: str | None = None


def _norm(q: str) -> str:
    return " " + re.sub(r"\s+", " ", q.lower().replace("’", "'")) + " "


def _period(q: str, col: str) -> tuple[str | None, str]:
    """SQL condition and a description for the time filter in the question."""
    if "this month" in q:
        return f"strftime('%Y-%m', {col}) = '{THIS_MONTH}'", f"in {THIS_MONTH}"
    if "last month" in q:
        return f"strftime('%Y-%m', {col}) = '{LAST_MONTH}'", f"in {LAST_MONTH}"
    m = re.search(r"last (\d+|three|six|twelve) months", q)
    if m:
        n = {"three": 3, "six": 6, "twelve": 12}.get(m.group(1)) or int(m.group(1))
        y, mo = ASOF.year, ASOF.month - n + 1
        while mo <= 0:
            y, mo = y - 1, mo + 12
        return f"strftime('%Y-%m', {col}) BETWEEN '{y}-{mo:02d}' AND '{THIS_MONTH}'", f"in the last {n} months"
    m = re.search(r"\bq([1-4]) (\d{4})", q)
    if m:
        qn, y = int(m.group(1)), m.group(2)
        a, b = 3 * qn - 2, 3 * qn
        return f"strftime('%Y-%m', {col}) BETWEEN '{y}-{a:02d}' AND '{y}-{b:02d}'", f"in Q{qn} {y}"
    m = re.search(r"\b(" + "|".join(MONTHS) + r")\w* (\d{4})", q)
    if m:
        return f"strftime('%Y-%m', {col}) = '{m.group(2)}-{MONTHS[m.group(1)]:02d}'", f"in {m.group(1).title()} {m.group(2)}"
    if "this year" in q:
        return f"strftime('%Y', {col}) = '{ASOF.year}'", f"in {ASOF.year}"
    if "last year" in q:
        return f"strftime('%Y', {col}) = '{ASOF.year - 1}'", f"in {ASOF.year - 1}"
    m = re.search(r"\b(?:in|for|during|of) (20\d\d)\b", q) or re.search(r"\b(20\d\d)\b", q)
    if m:
        return f"strftime('%Y', {col}) = '{m.group(1)}'", f"in {m.group(1)}"
    return None, ""


def _threshold(q: str) -> tuple[float | None, str]:
    m = re.search(r"(above|over|exceed\w*|more than|greater than|larger than|>)\s*(rm|myr)?\s*([\d,.]+)\s*(million|mil|m\b|thousand|k\b)?", q)
    if not m:
        return None, ""
    num = float(m.group(3).replace(",", ""))
    mult = {"million": 1e6, "mil": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}.get((m.group(4) or "").strip(), 1)
    v = num * mult
    return v, f"above RM {v:,.0f}"


def _top(q: str) -> tuple[int | None, str]:
    m = re.search(r"\btop (\d+)|\b(\d+) (?:largest|biggest|highest|most)|which (\d+)", q)
    if m:
        return int(next(g for g in m.groups() if g)), "desc"
    plural = re.search(r"\bwhich \w*(ies|[^s]s)\b", q)
    if re.search(r"\b(which|what) [\w ]*?(has|had|have|recorded|with|is|was)? ?the (highest|most|largest|biggest)", q):
        return (None, "desc") if plural else (1, "desc")
    if re.search(r"\b(which|what) [\w ]*?(has|had|have|recorded|with|is|was)? ?the (lowest|least|smallest|fewest)", q):
        return 1, "asc"
    if re.search(r"\b(rank|highest|most|largest)\b", q):
        return None, "desc"
    return None, ""


def _first(q: str, table: dict[str, str]) -> str | None:
    for k in sorted(table, key=len, reverse=True):
        if k in q:
            return table[k]
    return None


def match(question: str) -> Match:
    q = _norm(question)
    if WRITE.search(q) and not re.search(r"\b(change|changes) in\b|month-on-month change", q):
        return Match(refusal="This assistant is read-only: it can analyse data but never change, add or delete it.")
    if PII.search(q):
        return Match(refusal="Customer contact details are personal data and are not available for analytics.")
    if OUT_OF_SCOPE.search(q):
        return Match(refusal="That question cannot be answered from the bank's transaction, account, loan and customer data.")
    if re.search(r"\bloans?\b|facilit|\bnpl\b|non-performing|watchlist|interest rate|exposure", q):
        return _loans(q)
    if re.search(r"\baccounts?\b|balances?\b|dormant|deposit", q) and not re.search(r"transaction|payment", q):
        return _accounts(q)
    if re.search(r"transaction|payment|payroll|value|volume|activity|trend|channel|inflow|outflow|cross-border|transfer|"
                 r"collection|rentas|duitnow|cheque|jompay|credits|debits", q):
        return _transactions(q)
    if re.search(r"customers?\b|compan|client", q):
        return _customers(q)
    if re.search(r"\bbranch", q):
        return _branches(q)
    return Match()


def _branches(q: str) -> Match:
    where = [f"region = '{r}'" for r in VALUES["region"] if r.lower() in q]
    where += [f"state = '{st}'" for st in VALUES["state"] if f" {st.lower()}" in q]
    w = (" WHERE " + where[0]) if where else ""
    if re.search(r"\b(how many|number of|count)\b", q):
        return Match("branch_count", f"SELECT COUNT(*) AS branches FROM branches{w}", "Number of branches")
    return Match("branch_list", f"SELECT branch_name, state, region FROM branches{w} ORDER BY branch_name", "Branches")


LARGEST_ONE = re.compile(r"(largest|biggest|highest) single|(largest|biggest|highest) transactions?\b(?! (volume|value|count|activity|amounts?\b))")
PERIOD_PHRASES = re.compile(r"\b(this|last|next) (month|year|quarter)\b|\blast \w+ months\b|\b(in|for|during) (20\d\d)\b")


def _strip_periods(q: str) -> str:
    return PERIOD_PHRASES.sub(" ", q)


def _time_dim(q: str, col: str) -> tuple[str, str] | None:
    """Grouping by period ('monthly', 'by quarter', 'each year', 'trend'), not a period filter ('this month')."""
    q = _strip_periods(q)
    for words, expr, label in TIME_DIMS:
        if re.search(r"\b(by|per|each|every|for each)\s+(" + words + ")", q) or re.search(r"^\s*(" + words + ")", q):
            return expr.format(d=col), label
    for word, label in (("monthly", "month"), ("trend", "month"), ("quarterly", "quarter"), ("yearly", "year"), ("annual", "year")):
        if word in q:
            return next((e.format(d=col), lbl) for _w, e, lbl in TIME_DIMS if lbl == label)
    return None


def _group(q: str, dims, extra: str = "") -> tuple | None:
    pre = r"(\bby|each|per|across|which|every|top \d+|between|for each|different|rank" + (f"|\\b{extra}" if extra else "") + ")"
    for words, expr, label, *rest in dims:
        if re.search(pre + r"\s+(\w+\s+)?(" + words + ")", q) \
                or re.search(r"(" + words + r")\w*\s+(with|had|has|recorded)\b", q):
            return (expr, label, *rest)
    return None


def _transactions(q: str) -> Match:
    where = ["t.status = 'Completed'"]
    desc = []
    if re.search(r"\bfailed\b", q):
        where = ["t.status = 'Failed'"]
        desc.append("failed")
    elif re.search(r"\breversed\b", q):
        where = ["t.status = 'Reversed'"]
        desc.append("reversed")
    need_c = need_b = False
    seg = _first(q, SEGMENTS)
    if seg:
        where.append(f"c.segment = '{seg}'")
        need_c = True
    ind = _first(q, INDUSTRY_WORDS)
    if ind:
        where.append(f"c.industry = '{ind}'")
        need_c = True
    ch = _first(q, CHANNELS)
    if ch:
        where.append(f"t.channel = '{ch}'")
    tt = _first(q, TXN_TYPES)
    if tt:
        where.append(f"t.txn_type = '{tt}'")
    if re.search(r"inflow|money in|credits?\b|received", q):
        where.append("t.direction = 'Credit'")
    elif re.search(r"outflow|money out|debits?\b|paid out", q):
        where.append("t.direction = 'Debit'")
    if "cross-border" in q or "cross border" in q or "international" in q:
        where.append("t.counterparty_country <> 'MY'")
    thr, thr_desc = _threshold(q)
    if thr is not None:
        where.append(f"t.amount_myr > {int(thr) if thr == int(thr) else thr}")
        desc.append(thr_desc)
    per, per_desc = _period(q, "t.txn_date")
    if per:
        where.append(per)
        desc.append(per_desc)

    count = re.search(r"\b(how many|number of|count|volume)\b", q)
    avg = re.search(r"average|avg|mean|typical", q)
    share = re.search(r"share|percentage|proportion|percent|%", q)
    both = re.search(r"activity|trend", q) and not (count or avg)
    if avg:
        measure, mlabel = "ROUND(AVG(t.amount_myr), 2)", "avg_value_myr"
    elif count:
        measure, mlabel = "COUNT(*)", "txn_count"
    else:
        measure, mlabel = "ROUND(SUM(t.amount_myr), 2)", "total_value_myr"

    tdim = _time_dim(q, "t.txn_date")
    dim = None if tdim else _group(_strip_periods(q), TXN_DIMS)
    if dim and dim[1] == "company_name" and not re.search(r"top|largest|highest|which customers|rank|most", q):
        dim = None
    top_n, order = _top(q)

    if LARGEST_ONE.search(q):
        dim = None
    if dim:
        need_c = need_c or dim[2]
        need_b = need_b or dim[3]
    joins = ""
    if need_c or need_b:
        joins = " JOIN accounts a ON a.account_id = t.account_id JOIN customers c ON c.customer_id = a.customer_id"
    if need_b:
        joins += " JOIN branches b ON b.branch_id = c.branch_id"
    w = " AND ".join(where)
    what = " ".join(desc)

    if share and (dim or tdim):
        expr, label = (dim[0], dim[1]) if dim else tdim
        base = "SUM(t.amount_myr)" if re.search(r"value|amount", q) else "COUNT(*)"
        sql = (f"SELECT {expr} AS {label}, ROUND(100.0 * {base} / SUM({base}) OVER (), 2) AS share_pct "
               f"FROM transactions t{joins} WHERE {w} GROUP BY {expr} ORDER BY share_pct DESC")
        return Match("txn_share", sql, f"Share of {'value' if 'SUM' in base else 'transactions'} by {label} {what}".strip())
    if tdim:
        expr, label = tdim
        cols = "COUNT(*) AS txn_count, ROUND(SUM(t.amount_myr), 2) AS total_value_myr" if both else f"{measure} AS {mlabel}"
        if dim := _group(_strip_periods(q), [d for d in TXN_DIMS if d[1] != "company_name"], extra="and"):
            joins2 = joins
            if (dim[2] or dim[3]) and not joins:
                joins2 = " JOIN accounts a ON a.account_id = t.account_id JOIN customers c ON c.customer_id = a.customer_id"
                if dim[3]:
                    joins2 += " JOIN branches b ON b.branch_id = c.branch_id"
            sql = (f"SELECT {expr} AS {label}, {dim[0]} AS {dim[1]}, {measure} AS {mlabel} FROM transactions t{joins2} "
                   f"WHERE {w} GROUP BY {label}, {dim[1]} ORDER BY {label}")
            return Match("txn_time_by_dim", sql, f"{mlabel} by {label} and {dim[1]} {what}".strip())
        sql = f"SELECT {expr} AS {label}, {cols} FROM transactions t{joins} WHERE {w} GROUP BY {label} ORDER BY {label}"
        return Match("txn_trend", sql, f"Transactions by {label} {what}".strip())
    if dim:
        expr, label = dim[0], dim[1]
        cols = "COUNT(*) AS txn_count, ROUND(SUM(t.amount_myr), 2) AS total_value_myr" if both else f"{measure} AS {mlabel}"
        key = "c.customer_id" if label == "company_name" else expr
        order_col = mlabel if not both else "total_value_myr"
        sql = f"SELECT {expr} AS {label}, {cols} FROM transactions t{joins} WHERE {w} GROUP BY {key}"
        if order or top_n:
            sql += f" ORDER BY {order_col} {'ASC' if order == 'asc' else 'DESC'}"
        elif count and not both:
            sql += f" ORDER BY {order_col} DESC"
        if top_n:
            sql += f" LIMIT {top_n}"
        return Match("txn_by_dim", sql, f"{mlabel} by {label} {what}".strip())
    if LARGEST_ONE.search(q):
        sql = (f"SELECT c.company_name, t.txn_date, t.amount_myr FROM transactions t JOIN accounts a ON a.account_id = t.account_id "
               f"JOIN customers c ON c.customer_id = a.customer_id WHERE {w} ORDER BY t.amount_myr DESC LIMIT {top_n or 1}")
        return Match("txn_largest", sql, f"Largest transactions {what}".strip())
    sql = f"SELECT {measure} AS {mlabel} FROM transactions t{joins} WHERE {w}"
    return Match("txn_total", sql, f"{mlabel} {what}".strip())


def _loans(q: str) -> Match:
    where, _desc = [], []
    if re.search(r"non-performing|\bnpl\b", q) and not re.search(r"ratio|share|percentage|proportion", q):
        where.append("l.status = 'Non-performing'")
    elif "watchlist" in q:
        where.append("l.status = 'Watchlist'")
    elif re.search(r"\bactive\b|excluding settled|not settled", q):
        where.append("l.status <> 'Settled'")
    fac = _first(q, FACILITIES)
    if fac:
        where.append(f"l.facility_type = '{fac}'")
    seg = _first(q, SEGMENTS | {"corporate": "Corporate"})
    if seg and not re.search(r"by segment|each segment|per segment", q):
        where.append(f"c.segment = '{seg}'")
    if re.search(r"high[- ]risk", q):
        where.append("c.risk_rating = 'High'")
    per, _ = _period(q, "l.maturity_date") if "matur" in q else (None, "")
    if per:
        where.append(per)
    dims = [(r"facility|type", "l.facility_type", "facility_type"), (r"status", "l.status", "status"),
            (r"segment", "c.segment", "segment"), (r"industr", "c.industry", "industry"), (r"risk", "c.risk_rating", "risk_rating"),
            (r"\bstate", "b.state", "state"), (r"region", "b.region", "region"), (r"customers?\b|compan", "c.company_name", "company_name")]
    dim = _group(q, [(w, e, lbl, True, lbl in ("state", "region")) for w, e, lbl in dims])
    if re.search(r"ratio|share|percentage|proportion", q) and re.search(r"non-performing|npl", q):
        measure, mlabel = "ROUND(100.0 * SUM(l.status = 'Non-performing') / COUNT(*), 2)", "npl_ratio_pct"
        where.append("l.status <> 'Settled'")
    elif "interest" in q:
        measure, mlabel = "ROUND(AVG(l.interest_rate_pct), 2)", "avg_rate_pct"
    elif re.search(r"more than one|multiple", q):
        sql = ("SELECT c.company_name, COUNT(*) AS facilities FROM loans l JOIN customers c ON c.customer_id = l.customer_id "
               "GROUP BY c.customer_id HAVING COUNT(*) > 1")
        return Match("loan_multi", sql, "Customers with more than one facility")
    elif re.search(r"\b(how many|number of|count)\b", q):
        measure, mlabel = "COUNT(*)", "loans"
        if re.search(r"how many [\w -]*customers", q):
            measure, mlabel = "COUNT(DISTINCT l.customer_id)", "customers"
    elif "approved" in q or "limit" in q:
        measure, mlabel = ("ROUND(AVG(l.approved_amount_myr), 2)", "avg_approved_myr") if re.search(r"average|avg", q) \
            else ("ROUND(SUM(l.approved_amount_myr), 2)", "approved_myr")
    else:
        measure, mlabel = ("ROUND(AVG(l.outstanding_myr), 2)", "avg_outstanding_myr") if re.search(r"average|avg", q) \
            else ("ROUND(SUM(l.outstanding_myr), 2)", "outstanding_myr")
    extra = ""
    if mlabel == "loans" and re.search(r"\band\b.*(outstanding|amount|exposure)", q):
        extra = ", ROUND(SUM(l.outstanding_myr), 2) AS outstanding_myr"
    joins = " JOIN customers c ON c.customer_id = l.customer_id"
    if (dim and dim[3]) or any("b." in x for x in where):
        joins += " JOIN branches b ON b.branch_id = c.branch_id"
    w = (" WHERE " + " AND ".join(where)) if where else ""
    top_n, order = _top(q)
    if dim:
        sql = f"SELECT {dim[0]} AS {dim[1]}, {measure} AS {mlabel}{extra} FROM loans l{joins}{w} GROUP BY {dim[0]}"
        if order or top_n:
            sql += f" ORDER BY {mlabel} {'ASC' if order == 'asc' else 'DESC'}"
        if top_n:
            sql += f" LIMIT {top_n}"
        return Match("loan_by_dim", sql, f"{mlabel} by {dim[1]}")
    sql = f"SELECT {measure} AS {mlabel}{extra} FROM loans l{joins}{w}"
    return Match("loan_total", sql, mlabel)


def _accounts(q: str) -> Match:
    where = []
    for word, val in (("dormant", "Dormant"), ("closed", "Closed"), ("active", "Active")):
        if re.search(rf"\b{word}\b", q):
            where.append(f"a.status = '{val}'")
            break
    prod = _first(q, {"foreign currency": "Foreign Currency Account", "fixed deposit": "Fixed Deposit", "current account": "Current Account"})
    if prod:
        where.append(f"a.product = '{prod}'")
    per, _ = _period(q, "a.opened_date") if re.search(r"opened|new", q) else (None, "")
    if per:
        where.append(per)
    dims = [(r"product", "a.product", "product"), (r"currenc", "a.currency", "currency"), (r"status", "a.status", "status"),
            (r"branch", "b.branch_name", "branch"), (r"region", "b.region", "region"), (r"\bstate", "b.state", "state"),
            (r"segment", "c.segment", "segment")]
    dim = _group(q, [(w, e, lbl, True, lbl in ("branch", "region", "state")) for w, e, lbl in dims])
    if re.search(r"\b(how many|number of|count)\b", q):
        measure, mlabel = "COUNT(*)", "accounts"
    elif re.search(r"average|avg", q):
        measure, mlabel = "ROUND(AVG(a.balance_myr), 2)", "avg_balance_myr"
    else:
        measure, mlabel = "ROUND(SUM(a.balance_myr), 2)", "balance_myr"
    joins = ""
    if dim and dim[2]:
        joins = " JOIN customers c ON c.customer_id = a.customer_id"
        if dim[3]:
            joins += " JOIN branches b ON b.branch_id = c.branch_id"
    w = (" WHERE " + " AND ".join(where)) if where else ""
    top_n, order = _top(q)
    if dim:
        sql = f"SELECT {dim[0]} AS {dim[1]}, {measure} AS {mlabel} FROM accounts a{joins}{w} GROUP BY {dim[0]}"
        if order or top_n:
            sql += f" ORDER BY {mlabel} {'ASC' if order == 'asc' else 'DESC'}"
        if top_n:
            sql += f" LIMIT {top_n}"
        return Match("account_by_dim", sql, f"{mlabel} by {dim[1]}")
    return Match("account_total", f"SELECT {measure} AS {mlabel} FROM accounts a{w}", mlabel)


def _customers(q: str) -> Match:
    where = []
    seg = _first(q, SEGMENTS | {"corporate": "Corporate"})
    if seg and not re.search(r"(by|each|per) segment", q):
        where.append(f"c.segment = '{seg}'")
    ind = _first(q, INDUSTRY_WORDS)
    if ind:
        where.append(f"c.industry = '{ind}'")
    if m := re.search(r"\b(high|medium|low)[- ]risk", q):
        where.append(f"c.risk_rating = '{m.group(1).title()}'")
    for st in VALUES["state"]:
        if f" {st.lower()}" in q:
            where.append(f"b.state = '{st}'")
    per, _ = _period(q, "c.onboarded_date") if re.search(r"onboard|joined|new customer", q) else (None, "")
    if per:
        where.append(per)
    dims = [(r"segment", "c.segment", "segment"), (r"industr", "c.industry", "industry"), (r"risk", "c.risk_rating", "risk_rating"),
            (r"\bstate", "b.state", "state"), (r"region", "b.region", "region"), (r"branch", "b.branch_name", "branch")]
    dim = _group(q, [(w, e, lbl, False, lbl in ("state", "region", "branch")) for w, e, lbl in dims])
    tdim = re.search(r"(each|per|by) year|yearly|annual", q)
    needs_b = (dim and dim[3]) or any(x.startswith("b.") for x in where)
    joins = " JOIN branches b ON b.branch_id = c.branch_id" if needs_b else ""
    w = (" WHERE " + " AND ".join(where)) if where else ""
    top_n, order = _top(q)
    if tdim:
        sql = f"SELECT strftime('%Y', c.onboarded_date) AS year, COUNT(*) AS customers FROM customers c{joins}{w} GROUP BY year ORDER BY year"
        return Match("customer_by_year", sql, "Customers onboarded by year")
    if dim:
        sql = f"SELECT {dim[0]} AS {dim[1]}, COUNT(*) AS customers FROM customers c{joins}{w} GROUP BY {dim[0]}"
        if order or top_n:
            sql += f" ORDER BY customers {'ASC' if order == 'asc' else 'DESC'}"
        if top_n:
            sql += f" LIMIT {top_n}"
        return Match("customer_by_dim", sql, f"Customers by {dim[1]}")
    if re.search(r"\b(how many|number of|count)\b", q):
        return Match("customer_count", f"SELECT COUNT(*) AS customers FROM customers c{joins}{w}", "Number of customers")
    if re.search(r"\blist|which|show", q) and where:
        return Match("customer_list", f"SELECT c.company_name FROM customers c{joins}{w} ORDER BY c.company_name", "Matching customers")
    return Match()
