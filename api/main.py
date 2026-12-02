"""BankQuery AI HTTP API. Serves the React UI from frontend/dist when it has been built."""

from __future__ import annotations

import csv
import io
import json
import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from bankquery import config, data_gen, db, guard, schema
from bankquery.llm import get_llm
from bankquery.nl2sql import ask, run_sql
from bankquery.store import get_store

log = logging.getLogger("bankquery.api")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

FRONTEND = config.ROOT / "frontend" / "dist"
VERSION = "1.0.0"
DISCLAIMER = ("An independent AI engineering proof of concept developed for professional portfolio and educational purposes "
              "using synthetic or publicly available data. This application is not affiliated with or endorsed by any "
              "financial institution.")

SUGGESTED = [
    "What is the total corporate transaction value this month?",
    "Which industries recorded the highest transaction volume?",
    "Show monthly transaction trends.",
    "How many transactions exceeded RM 1 million?",
    "Compare transaction activity across different customer segments.",
    "What is the average transaction value by industry?",
    "What is the NPL ratio by segment?",
    "Number of transactions by year and channel.",
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not config.DB_PATH.exists():
        log.info("generating the synthetic bank (first start)")
        data_gen.build()
    get_store()
    _, info = get_llm()
    log.info("BankQuery AI ready; SQL generation: %s (%s)", info.label, info.reason)
    yield


app = FastAPI(title="BankQuery AI", version=VERSION, lifespan=lifespan,
              description="Natural-language analytics over a synthetic corporate bank. Generated SQL is validated and run read-only.")

_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()


@app.middleware("http")
async def middleware(request: Request, call_next):
    t0 = time.perf_counter()
    if request.method == "POST" and request.url.path.startswith("/api/"):
        ip = request.client.host if request.client else "?"
        now = time.time()
        with _hits_lock:
            q = _hits[ip]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= config.RATE_LIMIT_PER_MIN:
                return JSONResponse({"detail": "Rate limit reached: try again in a minute."}, status_code=429)
            q.append(now)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        log.info(json.dumps({"method": request.method, "path": request.url.path, "status": resp.status_code,
                             "ms": round((time.perf_counter() - t0) * 1000, 1)}))
    return resp


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=config.MAX_QUESTION_CHARS)
    mode: Literal["auto", "llm", "library"] = "auto"


class SqlRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=8000)


@app.get("/api/health")
def health():
    _, info = get_llm()
    return {"status": "ok", "version": VERSION, "llm": info.label, "llm_available": info.provider != "none",
            "llm_reason": info.reason, "as_of": config.AS_OF.isoformat(), "tables": schema.sample_counts(),
            "max_rows": config.MAX_ROWS, "timeout_s": config.QUERY_TIMEOUT_S, "disclaimer": DISCLAIMER}


@app.get("/api/schema")
def get_schema():
    return {"tables": schema.as_dict(), "glossary": schema.GLOSSARY, "restricted_tables": sorted(schema.RESTRICTED_TABLES),
            "allowed_functions": sorted(guard.ALLOWED_FUNCTIONS)}


@app.get("/api/examples")
def examples():
    return {"suggested": SUGGESTED}


@app.post("/api/query")
def query(req: QueryRequest):
    ans = ask(req.question, mode=req.mode)
    out = ans.to_dict()
    out["id"] = get_store().add(ans)
    return out


@app.post("/api/sql")
def edited_sql(req: SqlRequest):
    ans = run_sql(req.sql)
    out = ans.to_dict()
    out["id"] = get_store().add(ans)
    return out


@app.get("/api/history")
def history(limit: int = 50, status: str | None = None):
    return get_store().list(limit=min(max(limit, 1), 200), status=status)


def _rerun(entry: dict) -> db.QueryResult:
    if entry["status"] != "ok" or not entry["sql"]:
        raise HTTPException(409, "This query did not return results.")
    g = guard.check(entry["sql"])  # re-validated every time it is run
    if not g.ok:
        raise HTTPException(409, g.error)
    try:
        return db.run(g.sql)
    except db.QueryError as e:
        raise HTTPException(409, str(e)) from e


@app.get("/api/history/{qid}")
def history_entry(qid: int):
    entry = get_store().get(qid)
    if not entry:
        raise HTTPException(404, "No such query.")
    if entry["status"] == "ok":
        res = _rerun(entry)
        entry["columns"], entry["rows"], entry["truncated"] = res.columns, res.rows, res.truncated
    return entry


@app.get("/api/history/{qid}/csv")
def history_csv(qid: int):
    entry = get_store().get(qid)
    if not entry:
        raise HTTPException(404, "No such query.")
    res = _rerun(entry)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(res.columns)
    w.writerows(res.rows)
    body = "﻿" + buf.getvalue()  # BOM so Excel opens UTF-8 correctly
    return Response(body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="bankquery_{qid}.csv"'})


@app.get("/api/stats")
def stats():
    return get_store().stats()


@app.get("/api/evaluation")
def evaluation():
    out = {}
    for f in sorted((config.ROOT / "eval" / "results").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        out[f.stem] = {"set": d["set"], "mode": d["mode"], "model": d["model"], "aggregate": d["aggregate"],
                       "records": [{k: r[k] for k in ("id", "question", "category", "expect", "status", "correct", "reason")}
                                   for r in d["records"]]}
    return out


if FRONTEND.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = FRONTEND / path
        if path and f.is_file() and FRONTEND in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(FRONTEND / "index.html")
