import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { compact, fmt, type Cell, type Chart } from "../api";

// Categorical palette: distinguishable in order, readable on white.
export const PALETTE = ["#254A78", "#7C93B2", "#252B33", "#B07A2A", "#4F6F5F", "#A9B1BA", "#8C4A3C", "#5C5680"];

const label = (c: string) => c.replace(/_/g, " ");
const legendText = (c: string) => <span style={{ color: "#252B33" }}>{label(c)}</span>;

type Props = { columns: string[]; rows: Cell[][]; chart: Chart };

export function ResultChart({ columns, rows, chart }: Props) {
  if (chart.type === "table" || rows.length === 0) return null;

  if (chart.type === "kpi") {
    const r = rows[0];
    const head = (chart.label ?? []).map((i) => String(r[i])).join(" · ");
    return (
      <div className="kpis">
        {chart.values.map((i) => (
          <div className="kpi" key={i}>
            <b>{fmt(r[i], columns[i])}</b>
            <span>
              {label(columns[i])}
              {head ? ` — ${head}` : ""}
            </span>
          </div>
        ))}
      </div>
    );
  }

  const tick = { fontSize: 11.5, fill: "#5B636D" };
  const tip = (v: number, name: string) => [fmt(v, name), label(name)];

  if (chart.type === "grouped") {
    // long -> wide: one row per x, one key per series value
    const keys = [...new Set(rows.map((r) => String(r[chart.series])))].sort();
    const byX = new Map<string, Record<string, string | number>>();
    for (const r of rows) {
      const x = String(r[chart.x]);
      const o = byX.get(x) ?? { x };
      o[String(r[chart.series])] = Number(r[chart.y]) || 0;
      byX.set(x, o);
    }
    const data = [...byX.values()].sort((a, b) => (chart.line ? String(a.x).localeCompare(String(b.x)) : 0));
    const yName = columns[chart.y];
    const Wrap = chart.line ? LineChart : BarChart;
    return (
      <div className="chart-box" role="img" aria-label={`${label(yName)} by ${label(columns[chart.x])} and ${label(columns[chart.series])}`}>
        <ResponsiveContainer width="100%" height="100%">
          <Wrap data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
            <CartesianGrid stroke="#E6E8EB" vertical={false} />
            <XAxis dataKey="x" tick={tick} />
            <YAxis tick={tick} tickFormatter={compact} width={64} />
            <Tooltip formatter={(v: number) => fmt(v, yName)} />
            <Legend wrapperStyle={{ fontSize: 12 }} formatter={legendText} />
            {keys.map((k, i) =>
              chart.line ? (
                <Line key={k} dataKey={k} stroke={PALETTE[i % PALETTE.length]} strokeWidth={2} dot={false} />
              ) : (
                <Bar key={k} dataKey={k} fill={PALETTE[i % PALETTE.length]} radius={[3, 3, 0, 0]} />
              ),
            )}
          </Wrap>
        </ResponsiveContainer>
      </div>
    );
  }

  const data = rows.map((r) => {
    const o: Record<string, string | number> = { x: String(r[chart.x]) };
    for (const i of chart.y) o[columns[i]] = Number(r[i]) || 0;
    return o;
  });
  // Two measures of very different size (count vs RM value) get their own axes.
  const ys = chart.y.map((i) => columns[i]);
  const max = (k: string) => Math.max(...data.map((d) => Math.abs(Number(d[k]) || 0)));
  const dual = ys.length === 2 && max(ys[0]) > 0 && max(ys[1]) > 0 && Math.max(max(ys[0]), max(ys[1])) / Math.min(max(ys[0]), max(ys[1])) > 20;
  const shown = ys.slice(0, dual ? 2 : 3);

  if (chart.type === "line") {
    return (
      <div className="chart-box" role="img" aria-label={`${shown.map(label).join(" and ")} over ${label(columns[chart.x])}`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: dual ? 8 : 16, bottom: 8, left: 8 }}>
            <CartesianGrid stroke="#E6E8EB" vertical={false} />
            <XAxis dataKey="x" tick={tick} minTickGap={16} />
            <YAxis yAxisId="a" tick={tick} tickFormatter={compact} width={64} />
            {dual && <YAxis yAxisId="b" orientation="right" tick={tick} tickFormatter={compact} width={64} />}
            <Tooltip formatter={tip} />
            {shown.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} formatter={legendText} />}
            {shown.map((k, i) => (
              <Line key={k} yAxisId={dual && i === 1 ? "b" : "a"} dataKey={k} stroke={PALETTE[i]} strokeWidth={2} dot={data.length <= 24} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    );
  }

  // bar
  const horizontal = chart.horizontal || data.length > 12;
  const h = horizontal ? Math.max(260, data.length * (dual ? 34 : 26) + 60) : 340;
  return (
    <div className="chart-box" style={{ height: h }} role="img" aria-label={`${shown.map(label).join(" and ")} by ${label(columns[chart.x])}`}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout={horizontal ? "vertical" : "horizontal"} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
          <CartesianGrid stroke="#E6E8EB" horizontal={!horizontal} vertical={horizontal} />
          {horizontal ? (
            <>
              <YAxis type="category" dataKey="x" tick={tick} width={150} interval={0} />
              <XAxis xAxisId="a" type="number" tick={tick} tickFormatter={compact} />
              {dual && <XAxis xAxisId="b" type="number" orientation="top" tick={tick} tickFormatter={compact} />}
            </>
          ) : (
            <>
              <XAxis dataKey="x" tick={tick} interval={0} />
              <YAxis yAxisId="a" tick={tick} tickFormatter={compact} width={64} />
              {dual && <YAxis yAxisId="b" orientation="right" tick={tick} tickFormatter={compact} width={64} />}
            </>
          )}
          <Tooltip formatter={tip} cursor={{ fill: "#F1F4F9" }} />
          {shown.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} formatter={legendText} />}
          {shown.map((k, i) => (
            <Bar
              key={k}
              dataKey={k}
              fill={PALETTE[i]}
              radius={horizontal ? [0, 3, 3, 0] : [3, 3, 0, 0]}
              {...(horizontal ? { xAxisId: dual && i === 1 ? "b" : "a" } : { yAxisId: dual && i === 1 ? "b" : "a" })}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function ResultTable({ columns, rows }: { columns: string[]; rows: Cell[][] }) {
  const numeric = columns.map((_, i) => rows.some((r) => typeof r[i] === "number"));
  return (
    <div className="result-table">
      <table>
        <thead>
          <tr>
            {columns.map((c, i) => (
              <th key={c + i} className={numeric[i] ? "num" : ""}>
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, ri) => (
            <tr key={ri}>
              {r.map((v, i) => (
                <td key={i} className={numeric[i] ? "num" : ""}>
                  {fmt(v, columns[i])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
