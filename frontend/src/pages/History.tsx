import { useEffect, useState } from "react";
import { api, csvUrl, STATUS_LABEL, STATUS_TAG, type HistoryRow } from "../api";

const FILTERS = [
  ["", "All"],
  ["ok", "Answered"],
  ["refused", "Declined"],
  ["blocked", "Blocked"],
  ["no_match", "Not understood"],
  ["error", "Errors"],
] as const;

export function History({ navigate }: { navigate: (h: string) => void }) {
  const [rows, setRows] = useState<HistoryRow[] | null>(null);
  const [status, setStatus] = useState("");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setRows(null);
    api.history(status || undefined).then(setRows).catch((e: Error) => setErr(e.message));
  }, [status]);

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Query history</h1>
          <p>
            Every question asked on this server, newest first. The history stores the question and the validated SQL, not the result
            rows: opening an entry or downloading its CSV re-validates the SQL and runs it again.
          </p>
        </div>
      </div>
      <div className="card">
        <div className="card-h">
          <div className="filters seg">
            {FILTERS.map(([k, l]) => (
              <button key={k} className={status === k ? "on" : ""} onClick={() => setStatus(k)}>
                {l}
              </button>
            ))}
          </div>
          <span className="spacer" />
          {rows && <span className="small muted">{rows.length} shown</span>}
        </div>
        {err && <div className="notice err">{err}</div>}
        {!rows && !err && <div className="empty">Loading…</div>}
        {rows && rows.length === 0 && <div className="empty">No queries yet. Ask one on the Ask page.</div>}
        {rows && rows.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When (UTC)</th>
                  <th>Question</th>
                  <th>Outcome</th>
                  <th>Source</th>
                  <th className="num">Rows</th>
                  <th className="num">Time</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className="click" onClick={() => navigate(`#/ask?id=${r.id}`)}>
                    <td className="mono small" style={{ whiteSpace: "nowrap" }}>
                      {r.created_at.replace("T", " ").slice(0, 19)}
                    </td>
                    <td>
                      {r.question}
                      {r.status !== "ok" && r.message && <div className="small muted">{r.message}</div>}
                    </td>
                    <td>
                      <span className={`tag ${STATUS_TAG[r.status]}`}>{STATUS_LABEL[r.status]}</span>
                      {r.attempts > 1 && <span className="tag warn" style={{ marginLeft: 4 }}>repaired</span>}
                    </td>
                    <td className="small">{r.mode === "llm" ? r.model : r.mode === "sql" ? "edited SQL" : "library"}</td>
                    <td className="num">{r.status === "ok" ? r.row_count.toLocaleString() : "—"}</td>
                    <td className="num">{Math.round(r.total_ms)} ms</td>
                    <td onClick={(e) => e.stopPropagation()}>
                      {r.status === "ok" && (
                        <a className="btn small" href={csvUrl(r.id)} download>
                          CSV
                        </a>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
