"""Query history and monitoring (SQLAlchemy ORM over a separate, writable SQLite file).

The analytics database is never written. History lives in config.STATE_DIR/history.db and stores the question,
the validated SQL, the outcome and stage timings; result rows are not stored (they are re-computed from the
validated SQL when a history entry is reopened or exported, which is cheap and keeps the history file small).
"""

from __future__ import annotations

import json
import statistics
import threading
from datetime import UTC, datetime

from sqlalchemy import Boolean, Float, Integer, String, Text, create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from . import config


class Base(DeclarativeBase):
    pass


class QueryLog(Base):
    __tablename__ = "queries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[str] = mapped_column(String(32), index=True)
    question: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), index=True)
    model: Mapped[str] = mapped_column(String(80), default="")
    sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[str] = mapped_column(Text, default="")
    message: Mapped[str] = mapped_column(Text, default="")
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    total_ms: Mapped[float] = mapped_column(Float, default=0.0)
    llm_ms: Mapped[float] = mapped_column(Float, default=0.0)
    db_ms: Mapped[float] = mapped_column(Float, default=0.0)
    detail_json: Mapped[str] = mapped_column(Text, default="{}")  # guard checks, attempts, chart, timings, examples


class Store:
    def __init__(self, url: str | None = None):
        if url is None:
            config.STATE_DIR.mkdir(parents=True, exist_ok=True)
            url = f"sqlite:///{(config.STATE_DIR / 'history.db').as_posix()}"
        self.engine = create_engine(url, connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self._lock = threading.Lock()

    def add(self, ans) -> int:
        t = ans.timings_ms
        detail = {"guard": ans.guard, "attempts": ans.attempts, "chart": ans.chart, "timings_ms": t,
                  "examples": ans.examples, "template": ans.template, "columns": ans.columns}
        row = QueryLog(created_at=datetime.now(UTC).isoformat(timespec="seconds"), question=ans.question[:1000], mode=ans.mode,
                       status=ans.status, model=ans.model[:80], sql=ans.sql, explanation=ans.explanation[:1000],
                       message=ans.message[:1000], row_count=len(ans.rows), truncated=ans.truncated, attempts=len(ans.attempts),
                       total_ms=t.get("total", 0.0), llm_ms=t.get("llm", 0.0), db_ms=t.get("db", 0.0), detail_json=json.dumps(detail))
        with self._lock, Session(self.engine) as s:
            s.add(row)
            s.commit()
            return row.id

    @staticmethod
    def _dict(r: QueryLog, detail: bool = False) -> dict:
        d = {"id": r.id, "created_at": r.created_at, "question": r.question, "mode": r.mode, "status": r.status, "model": r.model,
             "sql": r.sql, "explanation": r.explanation, "message": r.message, "row_count": r.row_count, "truncated": r.truncated,
             "attempts": r.attempts, "total_ms": r.total_ms, "llm_ms": r.llm_ms, "db_ms": r.db_ms}
        if detail:
            d["detail"] = json.loads(r.detail_json or "{}")
        return d

    def list(self, limit: int = 50, status: str | None = None) -> list[dict]:
        with Session(self.engine) as s:
            q = select(QueryLog).order_by(QueryLog.id.desc()).limit(limit)
            if status:
                q = q.where(QueryLog.status == status)
            return [self._dict(r) for r in s.scalars(q)]

    def get(self, qid: int) -> dict | None:
        with Session(self.engine) as s:
            r = s.get(QueryLog, qid)
            return self._dict(r, detail=True) if r else None

    def stats(self) -> dict:
        with Session(self.engine) as s:
            by_status = dict(s.execute(select(QueryLog.status, func.count()).group_by(QueryLog.status)).all())
            by_mode = dict(s.execute(select(QueryLog.mode, func.count()).group_by(QueryLog.mode)).all())
            recent = s.execute(select(QueryLog.total_ms, QueryLog.llm_ms, QueryLog.db_ms, QueryLog.mode)
                               .order_by(QueryLog.id.desc()).limit(500)).all()
        def p(vals, q):
            vals = sorted(v for v in vals if v)
            return round(vals[min(len(vals) - 1, int(q * (len(vals) - 1)))], 1) if vals else None
        total = sum(by_status.values())
        llm_runs = [r for r in recent if r.mode == "llm"]
        return {
            "queries": total,
            "by_status": by_status,
            "by_mode": by_mode,
            "success_rate_pct": round(100 * by_status.get("ok", 0) / total, 1) if total else None,
            "blocked": by_status.get("blocked", 0),
            "latency_ms": {
                "total_p50": p([r.total_ms for r in recent], 0.5), "total_p95": p([r.total_ms for r in recent], 0.95),
                "llm_p50": p([r.llm_ms for r in llm_runs], 0.5), "db_p50": p([r.db_ms for r in recent], 0.5),
                "db_max": max((r.db_ms for r in recent), default=None),
                "llm_mean": round(statistics.mean([r.llm_ms for r in llm_runs]), 1) if llm_runs else None,
            },
            "window": len(recent),
        }


_store: Store | None = None


def get_store() -> Store:
    global _store
    if _store is None:
        _store = Store()
    return _store
