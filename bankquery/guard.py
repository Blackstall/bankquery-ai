"""SQL guard: decide whether a generated query may run, and make it safe to run.

This is the first of three layers (the others are the read-only connection and the SQLite authorizer in db.py).
Every check is recorded so the UI can show why a query was accepted or refused.

Checks, in order:
1. one statement, parsable as SQLite;
2. read-only: the statement is a SELECT (WITH, UNION and subqueries allowed) and contains no write, DDL, PRAGMA,
   ATTACH or transaction node anywhere;
3. tables: only the analytics tables in schema.ALLOWED (CTE names allowed); restricted tables refused by name;
4. columns: every column exists in a referenced table or is an alias defined in the query;
5. functions: only an allow-list of SQLite functions;
6. row limit: a LIMIT of at most config.MAX_ROWS is added or tightened.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.dialects.sqlite import SQLite
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

from . import config
from .schema import ALLOWED, JOIN_PATHS, RESTRICTED_TABLES

# SQLite functions an analytics query may call. Anything else (load_extension, readfile, randomblob, sqlite_*,
# pragma table-valued functions, ...) is refused here and again by the authorizer.
ALLOWED_FUNCTIONS = frozenset({
    "count", "sum", "avg", "min", "max", "total", "group_concat", "round", "abs", "coalesce", "ifnull", "nullif", "iif",
    "strftime", "date", "datetime", "julianday", "time", "unixepoch", "substr", "substring", "lower", "upper", "length",
    "trim", "ltrim", "rtrim", "replace", "instr", "printf", "format", "like", "glob", "typeof", "cast", "char",
    "row_number", "rank", "dense_rank", "ntile", "lag", "lead", "first_value", "last_value", "percent_rank", "cume_dist",
    "nth_value", "sign", "ceil", "ceiling", "floor", "power", "pow", "sqrt", "ln", "log", "exp", "mod",
})

FORBIDDEN_NODES = (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command, exp.Pragma,
                   exp.Merge, exp.Transaction, exp.Commit, exp.Rollback, exp.Set, exp.Use, exp.Into, exp.LoadData,
                   exp.Attach, exp.Detach, exp.Analyze, exp.TruncateTable)

READ_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)

_SQLITE = SQLite()
_FENCE = re.compile(r"^```(?:sql|sqlite)?\s*|\s*```$", re.IGNORECASE)


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class GuardResult:
    ok: bool
    sql: str  # the statement that will run (normalised, with limit) or the cleaned input when refused
    checks: list[Check] = field(default_factory=list)
    error: str = ""
    tables: list[str] = field(default_factory=list)
    limit_applied: bool = False

    def to_dict(self) -> dict:
        return {"ok": self.ok, "sql": self.sql, "error": self.error, "tables": self.tables,
                "limit_applied": self.limit_applied, "checks": [c.__dict__ for c in self.checks]}


def clean(sql: str) -> str:
    s = (sql or "").strip()
    s = _FENCE.sub("", s).strip()
    s = re.sub(r"^(sql|sqlite|query)\s*:\s*", "", s, flags=re.IGNORECASE)
    return s.rstrip().rstrip(";").strip()


_NOT_FUNCTIONS = frozenset({"in", "exists", "over", "using", "values", "as", "from", "join", "on", "select", "where",
                            "and", "or", "not", "case", "when", "then", "else", "by", "with", "union", "all", "distinct",
                            "between", "is", "filter", "window", "any", "some", "recursive", "intersect", "except",
                            "partition", "having", "limit", "offset", "end"})


def called_functions(sql: str) -> set[str]:
    """Function names exactly as written (a name followed by '('). sqlglot's AST renames SQLite functions
    (strftime becomes TimeToStr), so the allow-list is checked on tokens instead."""
    toks = _SQLITE.tokenize(sql)
    out = set()
    for a, b in itertools.pairwise(toks):
        word = a.text.lower()
        if b.token_type == TokenType.L_PAREN and re.fullmatch(r"[a-z_][a-z0-9_]*", word) and word not in _NOT_FUNCTIONS:
            out.add(word)
    return out


def _fail(res: GuardResult, name: str, detail: str) -> GuardResult:
    res.checks.append(Check(name, False, detail))
    res.ok, res.error = False, detail
    return res


def check(sql: str, max_rows: int = config.MAX_ROWS) -> GuardResult:
    text = clean(sql)
    res = GuardResult(False, text)
    if not text:
        return _fail(res, "Single statement", "No SQL was produced.")
    if len(text) > 8000:
        return _fail(res, "Single statement", "The query is too long.")

    try:
        statements = [s for s in sqlglot.parse(text, read="sqlite") if s is not None]
    except SqlglotError as e:  # ParseError, TokenError (unbalanced quotes), ...: never let model output crash the guard
        msg = str(e).splitlines()[0][:300]
        return _fail(res, "Single statement", f"The SQL could not be parsed: {msg}")
    if len(statements) != 1:
        # "SELECT 1; DROP TABLE loans" is a write attempt, not a formatting slip: report it as such (final, not repairable)
        writer = next((s for s in statements if not isinstance(s, READ_ROOTS) or any(isinstance(n, FORBIDDEN_NODES) for n in s.walk())), None)
        if writer is not None:
            return _fail(res, "Read-only", f"Only SELECT queries are allowed; found {type(writer).__name__.upper()} in a second statement.")
        return _fail(res, "Single statement", f"Exactly one statement is allowed; found {len(statements)}.")
    tree = statements[0]
    res.checks.append(Check("Single statement", True, "One SQLite statement"))

    bad = next((n for n in tree.walk() if isinstance(n, FORBIDDEN_NODES)), None)
    if not isinstance(tree, READ_ROOTS) or bad is not None:
        kind = type(bad or tree).__name__.upper()
        return _fail(res, "Read-only", f"Only SELECT queries are allowed; found {kind}.")
    res.checks.append(Check("Read-only", True, "SELECT only"))

    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    tables = sorted({t.name.lower() for t in tree.find_all(exp.Table) if t.name} - ctes)
    restricted = [t for t in tables if t in RESTRICTED_TABLES]
    if restricted:
        return _fail(res, "Allowed tables", f"Table {restricted[0]} contains personal data and cannot be queried.")
    unknown = [t for t in tables if t not in ALLOWED]
    if unknown:
        return _fail(res, "Allowed tables", f"Unknown or disallowed table: {', '.join(unknown)}. "
                                           f"Available tables: {', '.join(ALLOWED)}.")
    if any(isinstance(t.this, exp.Func) for t in tree.find_all(exp.Table)):
        return _fail(res, "Allowed tables", "Table-valued functions are not allowed.")
    res.tables = tables
    res.checks.append(Check("Allowed tables", True, ", ".join(tables) or "none"))

    known = set().union(*(ALLOWED[t] for t in tables)) if tables else set()
    aliases = {a.alias.lower() for a in tree.find_all(exp.Alias) if a.alias}
    for cte in tree.find_all(exp.CTE):
        aliases |= {c.name.lower() for c in (cte.args.get("alias").columns if cte.args.get("alias") else [])}
        body = cte.this
        if isinstance(body, exp.Select):
            aliases |= {e.alias_or_name.lower() for e in body.expressions}
    for sub in tree.find_all(exp.Subquery):
        if isinstance(sub.this, exp.Select):
            aliases |= {e.alias_or_name.lower() for e in sub.this.expressions}
    bad_cols = sorted({c.name.lower() for c in tree.find_all(exp.Column)
                       if c.name and not isinstance(c.this, exp.Star) and c.name.lower() not in known | aliases})
    alias_table = {t.alias_or_name.lower(): t.name.lower() for t in tree.find_all(exp.Table) if t.name.lower() in ALLOWED}
    if not bad_cols:  # a qualified column must exist in the table its qualifier names (b.customer_id where b = branches)
        bad_cols = sorted({f"{c.table}.{c.name}" for c in tree.find_all(exp.Column)
                           if c.table and c.name and c.table.lower() in alias_table
                           and c.name.lower() not in ALLOWED[alias_table[c.table.lower()]]})
    if bad_cols:
        hint = "; ".join(f"{t}({', '.join(sorted(ALLOWED[t]))})" for t in tables)
        return _fail(res, "Known columns", f"Unknown column: {', '.join(bad_cols)}. Columns of the tables used: {hint}.")
    res.checks.append(Check("Known columns", True, "All columns exist"))

    # Every key in this schema has the same name on both sides (account_id = account_id), so a join that equates two
    # differently named columns (t.account_id = c.customer_id) runs but silently returns nothing or the wrong rows.
    for j in tree.find_all(exp.Join):
        on = j.args.get("on")
        for eq in (on.find_all(exp.EQ) if on is not None else []):
            left, right = eq.this, eq.expression
            if isinstance(left, exp.Column) and isinstance(right, exp.Column) and left.name.lower() != right.name.lower():
                return _fail(res, "Join keys", f"Join condition {left.sql()} = {right.sql()} compares different keys. "
                                               f"Join paths: {JOIN_PATHS}.")
    res.checks.append(Check("Join keys", True, "Joins use matching keys"))

    funcs = called_functions(text) - ctes
    disallowed = sorted(funcs - ALLOWED_FUNCTIONS)
    if disallowed:
        return _fail(res, "Safe functions", f"Function not allowed: {', '.join(disallowed)}.")
    res.checks.append(Check("Safe functions", True, ", ".join(sorted(funcs)) or "none"))

    limit_node = tree.args.get("limit")
    current = None
    if limit_node is not None:
        expr = limit_node.expression if isinstance(limit_node, exp.Limit) else None
        if isinstance(expr, exp.Literal) and expr.is_int:
            current = int(expr.this)
    if isinstance(tree, exp.Select):
        if current is None or current > max_rows:
            tree.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
            res.limit_applied = True
        out = tree.sql(dialect="sqlite", pretty=True)
    else:
        out = tree.sql(dialect="sqlite", pretty=True)
        if current is None or current > max_rows:
            out = f"SELECT * FROM (\n{out}\n) LIMIT {max_rows}"
            res.limit_applied = True
    res.checks.append(Check("Row limit", True, f"LIMIT {max_rows} added" if res.limit_applied else f"LIMIT {current}"))
    res.ok, res.sql = True, out
    return res
