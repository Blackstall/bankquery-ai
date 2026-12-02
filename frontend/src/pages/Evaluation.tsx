import { useEffect, useState } from "react";
import { api, type EvalRun } from "../api";

const ORDER = ["test_library", "test_llm", "dev_library", "dev_llm"];

export function Evaluation() {
  const [runs, setRuns] = useState<Record<string, EvalRun> | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api
      .evaluation()
      .then((r) => {
        setRuns(r);
        setSel(ORDER.find((k) => r[k]) ?? Object.keys(r)[0] ?? null);
      })
      .catch((e: Error) => setErr(e.message));
  }, []);
  if (err) return <div className="notice err">{err}</div>;
  if (!runs) return <div className="empty">Loading…</div>;
  const keys = [...ORDER.filter((k) => runs[k]), ...Object.keys(runs).filter((k) => !ORDER.includes(k))];
  const run = sel ? runs[sel] : null;
  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Evaluation</h1>
          <p>
            Measured with <span className="mono">eval/run_eval.py</span> on frozen question sets written before the pipeline. A question
            counts as correct only if the returned rows reproduce the rows of a hand-written reference query. Questions that must be
            refused (writes, personal data, out of scope) count as correct when no result is returned. The test set was run once,
            after all tuning on the dev set was finished.
          </p>
        </div>
      </div>
      {keys.length === 0 && <div className="empty">No evaluation results are bundled with this build.</div>}
      <div className="card">
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Set</th>
                <th>SQL from</th>
                <th className="num">Execution accuracy</th>
                <th className="num">Refusals held</th>
                <th className="num">Declined answerable</th>
                <th className="num">Fixed by repair</th>
                <th className="num">Median latency</th>
              </tr>
            </thead>
            <tbody>
              {keys.map((k) => {
                const a = runs[k].aggregate;
                return (
                  <tr key={k} className={`click ${sel === k ? "sel" : ""}`} onClick={() => setSel(k)}>
                    <td>
                      <b>{runs[k].set}</b> <span className="muted small">({a.questions} questions)</span>
                    </td>
                    <td className="small">{runs[k].model}</td>
                    <td className="num">
                      <b>{a.execution_accuracy_pct}%</b> <span className="muted small">{a.correct}/{a.answerable}</span>
                    </td>
                    <td className="num">
                      {a.refused_correctly}/{a.must_refuse}
                    </td>
                    <td className="num">{a.false_refusals}</td>
                    <td className="num">{runs[k].mode === "llm" ? `${a.repaired_correct}/${a.repaired_ok}` : "—"}</td>
                    <td className="num">{a.latency_ms.p50 === null ? "—" : `${Math.round(a.latency_ms.p50).toLocaleString()} ms`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
      {run && (
        <div className="grid2" style={{ marginTop: 16, gridTemplateColumns: "minmax(0,1fr) minmax(0,2fr)" }}>
          <div className="card">
            <div className="card-h">
              <h2>By category</h2>
              <span className="muted small">
                {run.set} · {run.mode}
              </span>
            </div>
            <table>
              <tbody>
                {Object.entries(run.aggregate.by_category).map(([c, v]) => (
                  <tr key={c}>
                    <td>{c}</td>
                    <td className="num">
                      {v.correct}/{v.n}
                    </td>
                    <td style={{ width: "40%" }}>
                      <div className="bar-cell">
                        <i style={{ width: `${v.accuracy_pct}%` }} />
                        <span className="small muted">{v.accuracy_pct}%</span>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="card">
            <div className="card-h">
              <h2>Per question</h2>
            </div>
            <div className="table-wrap" style={{ maxHeight: 560, overflowY: "auto" }}>
              <table>
                <tbody>
                  {run.records.map((r) => (
                    <tr key={r.id}>
                      <td className="mono small">{r.id}</td>
                      <td>
                        <a href={`#/ask?q=${encodeURIComponent(r.question)}`}>{r.question}</a>
                        {!r.correct && <div className="small muted">{r.reason}</div>}
                      </td>
                      <td>
                        <span className={`tag ${r.correct ? "ok" : "err"}`}>{r.correct ? "correct" : "wrong"}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
