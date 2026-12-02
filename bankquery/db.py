"""Read-only query execution: the second and third safety layers.

* The database file is opened with `mode=ro` and `PRAGMA query_only=ON`; SQLite itself refuses any write.
* An authorizer callback is installed on every connection. It allows only SELECT, reads of the analytics tables'
  columns, and calls to allow-listed functions; everything else (other tables such as customer_contacts or
  sqlite_master, PRAGMA, ATTACH, writes, recursive CTEs) is denied while the statement is being compiled.
* A progress handler interrupts any statement that runs longer than config.QUERY_TIMEOUT_S, and at most
  config.MAX_ROWS rows are fetched.

Connections come from a SQLAlchemy engine (NullPool: a fresh, configured connection per query; SQLite opens in
microseconds), so the same code would work behind a pooled server database with a read-only role.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass

from sqlalchemy import create_engine, event
from sqlalchemy.pool import NullPool

from . import config
from .guard import ALLOWED_FUNCTIONS
from .schema import ALLOWED


class QueryError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind  # timeout | denied | sql_error


def _authorizer(action, arg1, arg2, _db, _trigger):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        cols = ALLOWED.get((arg1 or "").lower())
        # arg2 is '' when a table is read without a specific column (e.g. COUNT(*))
        if cols is not None and (not arg2 or arg2.lower() in cols):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_OK if (arg2 or "").lower() in ALLOWED_FUNCTIONS else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_DENY


def _connect() -> sqlite3.Connection:
    if not config.DB_PATH.exists():
        raise QueryError("sql_error", f"Database not found at {config.DB_PATH}; run python -m bankquery.data_gen")
    con = sqlite3.connect(f"file:{config.DB_PATH.as_posix()}?mode=ro", uri=True, check_same_thread=False)
    con.execute("PRAGMA query_only = ON")
    return con


engine = create_engine("sqlite://", creator=_connect, poolclass=NullPool)


@event.listens_for(engine, "checkout")
def _lock_down(dbapi_conn, _record, _proxy):
    # Installed at checkout, after SQLAlchemy's own connect-time PRAGMAs, so every query we run is authorised.
    dbapi_conn.set_authorizer(_authorizer)


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list]
    truncated: bool
    ms: float


def run(sql: str, timeout_s: float = config.QUERY_TIMEOUT_S, max_rows: int = config.MAX_ROWS) -> QueryResult:
    """Execute one already-validated SELECT. Raises QueryError."""
    t0 = time.perf_counter()
    deadline = t0 + timeout_s
    with engine.connect() as conn:
        raw = conn.connection.driver_connection
        raw.set_progress_handler(lambda: 1 if time.perf_counter() > deadline else 0, 20_000)
        try:
            cur = raw.execute(sql)
            columns = [d[0] for d in cur.description or []]
            rows = cur.fetchmany(max_rows + 1)
        except sqlite3.DatabaseError as e:  # OperationalError is a subclass
            msg = str(e)
            if "interrupted" in msg:
                raise QueryError("timeout", f"The query took longer than {timeout_s:g} s and was stopped.") from e
            if "not authorized" in msg or "prohibited" in msg:
                raise QueryError("denied", f"The database refused this query: {msg}.") from e
            raise QueryError("sql_error", msg) from e
        finally:
            raw.set_progress_handler(None, 0)
    truncated = len(rows) > max_rows
    return QueryResult(columns, [list(r) for r in rows[:max_rows]], truncated, (time.perf_counter() - t0) * 1000)
