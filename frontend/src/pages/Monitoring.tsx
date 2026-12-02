import { useEffect, useState } from "react";
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, STATUS_LABEL, type HistoryRow, type Stats } from "../api";

const STATUS_COLOR: Record<string, string> = { ok: "#1c7a4c", refused: "#c77d14", blocked: "#a8261d", error: "#7a1d17", no_match: "#8a94a3" };

export function Monitoring() {
  const [s, setS] = useState<Stats | null>(null);
  const [recent, setRecent] = useState<HistoryRow[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const load = () => {
    api.stats().then(setS).catch((e: Error) => setErr(e.message));
    api.history().then((r) => setRecent(r.filter((x) => x.status !== "ok").slice(0, 12))).catch(() => undefined);
  };
  useEffect(load, []);
  if (err) return <div className="notice err">{err}</div>;
  if (!s) return <div className="empty">Loading…</div>;
  const ms = (v: number | null) => (v === null ? "—" : `${Math.round(v).toLocaleString()} ms`);
  const statusData = Object.entries(s.by_status).map(([k, v]) => ({ k, label: STATUS_LABEL[k] ?? k, v }));
  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Monitoring</h1>
          <p>
            Live counters from this server's query log (latency figures use the last {s.window} queries). The log resets when a free
            hosting instance restarts.
          </p>
        </div>
        <span className="spacer" />
        <button className="btn small" onClick={load}>
          Refresh
        </button>
      </div>
      <div className="grid4">
        <div className="card stat">
          <b>{s.queries.toLocaleString()}</b>
          <span>queries</span>
        </div>
        <div className="card stat">
          <b>{s.success_rate_pct === null ? "—" : `${s.success_rate_pct}%`}</b>
          <span>returned results</span>
        </div>
        <div className="card stat">
          <b>{s.blocked}</b>
          <span>blocked by the validator</span>
        </div>
        <div className="card stat">
          <b>{ms(s.latency_ms.total_p50)}</b>
          <span>median end-to-end · p95 {ms(s.latency_ms.total_p95)}</span>
        </div>
      </div>
      <div className="grid2" style={{ marginTop: 16 }}>
        <div className="card">
          <div className="card-h">
            <h2>Outcomes</h2>
          </div>
          <div className="card-b" style={{ height: 230 }}>
            {statusData.length === 0 ? (
              <div className="empty">No queries yet.</div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={statusData} layout="vertical" margin={{ left: 8, right: 24 }}>
                  <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11.5 }} />
                  <YAxis type="category" dataKey="label" width={130} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Bar dataKey="v" name="queries" radius={[0, 3, 3, 0]}>
                    {statusData.map((d) => (
                      <Cell key={d.k} fill={STATUS_COLOR[d.k] ?? "#2557b8"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>
        <div className="card">
          <div className="card-h">
            <h2>Where the time goes</h2>
          </div>
          <div className="card-b">
            <table>
              <tbody>
                <tr>
                  <td>Language model call (median, LLM queries)</td>
                  <td className="num">{ms(s.latency_ms.llm_p50)}</td>
                </tr>
                <tr>
                  <td>Language model call (mean)</td>
                  <td className="num">{ms(s.latency_ms.llm_mean)}</td>
                </tr>
                <tr>
                  <td>Database execution (median)</td>
                  <td className="num">{s.latency_ms.db_p50 === null ? "—" : `${s.latency_ms.db_p50} ms`}</td>
                </tr>
                <tr>
                  <td>Database execution (slowest)</td>
                  <td className="num">{s.latency_ms.db_max === null ? "—" : `${s.latency_ms.db_max} ms`}</td>
                </tr>
                {Object.entries(s.by_mode).map(([k, v]) => (
                  <tr key={k}>
                    <td>Queries answered via {k === "llm" ? "language model" : k === "sql" ? "edited SQL" : "verified library"}</td>
                    <td className="num">{v}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-h">
          <h2>Recent declined, blocked and failed queries</h2>
        </div>
        {recent.length === 0 ? (
          <div className="empty">None.</div>
        ) : (
          <div className="table-wrap">
            <table>
              <tbody>
                {recent.map((r) => (
                  <tr key={r.id}>
                    <td style={{ width: "40%" }}>{r.question}</td>
                    <td>
                      <span className="tag" style={{ background: "#f3f4f6", color: STATUS_COLOR[r.status] }}>
                        {STATUS_LABEL[r.status]}
                      </span>
                    </td>
                    <td className="small muted">{r.message}</td>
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
