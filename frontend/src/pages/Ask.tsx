import { useEffect, useRef, useState } from "react";
import { api, csvUrl, STATUS_LABEL, STATUS_TAG, type Answer, type Health, type HistoryEntry } from "../api";
import { ResultChart, ResultTable } from "../components/ResultChart";

type Mode = "auto" | "llm" | "library";

function fromHistory(e: HistoryEntry): Answer {
  return {
    id: e.id,
    question: e.question,
    mode: e.mode,
    status: e.status,
    message: e.message,
    sql: e.sql,
    explanation: e.explanation,
    guard: e.detail.guard,
    columns: e.columns ?? [],
    rows: e.rows ?? [],
    truncated: e.truncated,
    chart: e.detail.chart ?? { type: "table" },
    attempts: e.detail.attempts ?? [],
    examples: e.detail.examples ?? [],
    model: e.model,
    timings_ms: e.detail.timings_ms ?? {},
    template: e.detail.template,
  };
}

export function Ask({ health, openId, preset }: { health: Health | null; openId: string | null; preset: string | null }) {
  const [question, setQuestion] = useState(preset ?? "");
  const [mode, setMode] = useState<Mode>("auto");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [ans, setAns] = useState<Answer | null>(null);
  const [suggested, setSuggested] = useState<string[]>([]);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [view, setView] = useState<"chart" | "table">("chart");
  const ran = useRef(false);

  useEffect(() => {
    api.examples().then((r) => setSuggested(r.suggested)).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (ran.current) return;
    ran.current = true;
    if (openId) {
      setBusy(true);
      api
        .entry(Number(openId))
        .then((e) => {
          const a = fromHistory(e);
          setAns(a);
          setQuestion(a.question);
        })
        .catch((e: Error) => setErr(e.message))
        .finally(() => setBusy(false));
    } else if (preset) {
      void run(preset, "auto");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function run(q: string, m: Mode = mode) {
    const text = q.trim();
    if (!text) return;
    setBusy(true);
    setErr(null);
    setEditing(false);
    try {
      const a = await api.query(text, m);
      setAns(a);
      setView(a.chart.type === "table" ? "table" : "chart");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function runEdited() {
    setBusy(true);
    setErr(null);
    try {
      const a = await api.sql(draft);
      setAns({ ...a, question: ans?.question ? `${ans.question} (edited SQL)` : a.question });
      setEditing(false);
      setView(a.chart.type === "table" ? "table" : "chart");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const llmOk = health?.llm_available ?? false;
  const t = ans?.timings_ms ?? {};
  const hasChart = ans && ans.status === "ok" && ans.chart.type !== "table" && ans.rows.length > 0;

  return (
    <div>
      <div className="card ask-box">
        <div className="ask-row">
          <textarea
            aria-label="Question"
            placeholder="Ask about transactions, accounts, loans, customers or branches, e.g. “Show monthly transaction trends.”"
            value={question}
            maxLength={500}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void run(question);
              }
            }}
          />
          <button className="btn primary" disabled={busy || !question.trim()} onClick={() => void run(question)}>
            {busy ? <span className="spin" /> : "Ask"}
          </button>
        </div>
        <div className="row" style={{ marginTop: 10 }}>
          <span className="small muted">SQL from</span>
          <div className="seg" role="group" aria-label="SQL generation mode">
            {(["auto", "llm", "library"] as Mode[]).map((m) => (
              <button
                key={m}
                className={mode === m ? "on" : ""}
                disabled={m === "llm" && !llmOk}
                title={m === "llm" && !llmOk ? health?.llm_reason : undefined}
                onClick={() => setMode(m)}
              >
                {m === "auto" ? "Auto" : m === "llm" ? "Language model" : "Verified library"}
              </button>
            ))}
          </div>
          <span className="small muted">
            {mode === "library" || (mode === "auto" && !llmOk)
              ? "Rule-based templates; no model involved. Declines questions it cannot parse."
              : `Model: ${health?.llm ?? "…"}`}
          </span>
        </div>
        <div className="chips">
          {suggested.map((s) => (
            <button
              key={s}
              className="chip"
              disabled={busy}
              onClick={() => {
                setQuestion(s);
                void run(s);
              }}
            >
              {s}
            </button>
          ))}
        </div>
      </div>

      {err && (
        <div className="notice err" style={{ marginTop: 16 }}>
          {err}
        </div>
      )}

      {!ans && !busy && !err && (
        <div className="empty">
          Every question becomes one SQL SELECT. The SQL is checked by a validator, run on a read-only connection, and shown
          next to the answer so you can check it.
        </div>
      )}

      {ans && (
        <div className="res-grid">
          <div className="card">
            <div className="card-h">
              <span className={`tag ${STATUS_TAG[ans.status]}`}>{STATUS_LABEL[ans.status]}</span>
              <span className={`tag ${ans.mode === "llm" ? "llm" : "grey"}`}>{ans.mode === "llm" ? ans.model : "Verified library"}</span>
              <span className="spacer" />
              {ans.status === "ok" && (
                <>
                  {hasChart && (
                    <div className="seg" role="group" aria-label="Result view">
                      <button className={view === "chart" ? "on" : ""} onClick={() => setView("chart")}>
                        Chart
                      </button>
                      <button className={view === "table" ? "on" : ""} onClick={() => setView("table")}>
                        Table
                      </button>
                    </div>
                  )}
                  <a className="btn small" href={csvUrl(ans.id)} download>
                    Download CSV
                  </a>
                </>
              )}
            </div>
            <div className="card-b stack">
              <div className="answer-line">{ans.question}</div>
              {ans.explanation && <div className="muted">{ans.explanation}</div>}
              {ans.status !== "ok" && <div className={`notice ${ans.status === "refused" || ans.status === "no_match" ? "warn" : "err"}`}>{ans.message}</div>}
              {ans.status === "ok" && ans.rows.length === 0 && <div className="notice info">The query ran but returned no rows.</div>}
              {ans.status === "ok" && ans.rows.length > 0 && (
                <>
                  {view === "chart" && hasChart ? (
                    <>
                      <ResultChart columns={ans.columns} rows={ans.rows} chart={ans.chart} />
                      {ans.chart.type === "kpi" && ans.rows.length === 1 && ans.columns.length > ans.chart.values.length + (ans.chart.label?.length ?? 0) && (
                        <ResultTable columns={ans.columns} rows={ans.rows} />
                      )}
                    </>
                  ) : (
                    <ResultTable columns={ans.columns} rows={ans.rows} />
                  )}
                  <div className="small muted">
                    {ans.rows.length.toLocaleString()} row{ans.rows.length === 1 ? "" : "s"}
                    {ans.truncated && ` · result capped at ${health?.max_rows ?? 1000} rows`}
                    {ans.guard?.limit_applied && " · LIMIT added by the validator"}
                  </div>
                </>
              )}
            </div>
          </div>

          <div className="stack" style={{ marginTop: 0 }}>
            <div className="card">
              <div className="card-h">
                <h2>SQL</h2>
                <span className="spacer" />
                {!editing && (
                  <button
                    className="btn small"
                    onClick={() => {
                      setDraft(ans.sql ?? ans.guard?.sql ?? "");
                      setEditing(true);
                    }}
                  >
                    Edit and re-run
                  </button>
                )}
              </div>
              <div className="card-b stack">
                {editing ? (
                  <>
                    <textarea className="sql" aria-label="SQL" value={draft} onChange={(e) => setDraft(e.target.value)} spellCheck={false} />
                    <div className="row">
                      <button className="btn primary small" disabled={busy || !draft.trim()} onClick={() => void runEdited()}>
                        Validate and run
                      </button>
                      <button className="btn small" onClick={() => setEditing(false)}>
                        Cancel
                      </button>
                      <span className="small muted">Edited SQL passes through the same validator and read-only connection.</span>
                    </div>
                  </>
                ) : ans.sql || ans.guard?.sql ? (
                  <pre className="sql">{ans.sql ?? ans.guard?.sql}</pre>
                ) : (
                  <div className="muted small">No SQL was produced for this question.</div>
                )}
                {ans.attempts.length > 1 &&
                  ans.attempts.slice(0, -1).map((a, i) => (
                    <div className="attempt" key={i}>
                      <b>Attempt {i + 1} rejected:</b> {a.error}
                      <div className="small">The model was shown this error and asked for a corrected query.</div>
                    </div>
                  ))}
              </div>
            </div>

            {ans.guard && (
              <div className="card">
                <div className="card-h">
                  <h2>Validation</h2>
                  <span className={`tag ${ans.guard.ok ? "ok" : "err"}`}>{ans.guard.ok ? "passed" : "rejected"}</span>
                </div>
                <div className="card-b">
                  <ul className="checks">
                    {ans.guard.checks.map((c) => (
                      <li key={c.name} className={c.passed ? "" : "fail"}>
                        <span className="i">{c.passed ? "✓" : "✗"}</span>
                        <span>{c.name}</span>
                        <span className="d">{c.detail}</span>
                      </li>
                    ))}
                    {ans.guard.ok && (
                      <li>
                        <span className="i">✓</span>
                        <span>Read-only run</span>
                        <span className="d">
                          query_only connection, SQLite authorizer, {health?.timeout_s ?? 5} s limit
                        </span>
                      </li>
                    )}
                  </ul>
                </div>
              </div>
            )}

            <div className="card">
              <div className="card-b timing">
                {t.llm !== undefined && <span>model {Math.round(t.llm)} ms</span>}
                {t.guard !== undefined && <span>validate {t.guard.toFixed(1)} ms</span>}
                {t.db !== undefined && <span>database {t.db.toFixed(1)} ms</span>}
                {t.total !== undefined && <span>total {Math.round(t.total)} ms</span>}
                {ans.template && <span>template {ans.template}</span>}
                {ans.examples.length > 0 && <span title="Few-shot examples retrieved for the prompt">examples {ans.examples.join(", ")}</span>}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
