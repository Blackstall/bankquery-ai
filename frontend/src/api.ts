export type Check = { name: string; passed: boolean; detail: string };
export type Guard = { ok: boolean; sql: string; error: string; tables: string[]; limit_applied: boolean; checks: Check[] };
export type Chart =
  | { type: "table" }
  | { type: "kpi"; values: number[]; label?: number[] }
  | { type: "line"; x: number; y: number[] }
  | { type: "bar"; x: number; y: number[]; horizontal: boolean }
  | { type: "grouped"; x: number; series: number; y: number; line: boolean };
export type Cell = string | number | null;
export type Status = "ok" | "refused" | "blocked" | "error" | "no_match";

export type Answer = {
  id: number;
  question: string;
  mode: string;
  status: Status;
  message: string;
  sql: string | null;
  explanation: string;
  guard: Guard | null;
  columns: string[];
  rows: Cell[][];
  truncated: boolean;
  chart: Chart;
  attempts: { sql: string | null; error: string | null }[];
  examples: string[];
  model: string;
  timings_ms: Record<string, number>;
  template: string | null;
};

export type HistoryRow = {
  id: number;
  created_at: string;
  question: string;
  mode: string;
  status: Status;
  model: string;
  sql: string | null;
  explanation: string;
  message: string;
  row_count: number;
  truncated: boolean;
  attempts: number;
  total_ms: number;
  llm_ms: number;
  db_ms: number;
};
export type HistoryEntry = HistoryRow & {
  detail: { guard: Guard | null; chart: Chart; timings_ms: Record<string, number>; examples: string[]; template: string | null; attempts: Answer["attempts"] };
  columns?: string[];
  rows?: Cell[][];
};

export type Health = {
  status: string;
  version: string;
  llm: string;
  llm_available: boolean;
  llm_reason: string;
  as_of: string;
  tables: Record<string, number>;
  max_rows: number;
  timeout_s: number;
  disclaimer: string;
};
export type Column = { name: string; type: string; description: string; values: string[] };
export type Table = { name: string; description: string; rows: number | null; columns: Column[] };
export type SchemaInfo = { tables: Table[]; glossary: string[]; restricted_tables: string[]; allowed_functions: string[] };
export type Stats = {
  queries: number;
  by_status: Record<string, number>;
  by_mode: Record<string, number>;
  success_rate_pct: number | null;
  blocked: number;
  latency_ms: { total_p50: number | null; total_p95: number | null; llm_p50: number | null; db_p50: number | null; db_max: number | null; llm_mean: number | null };
  window: number;
};
export type EvalAggregate = {
  questions: number;
  answerable: number;
  execution_accuracy_pct: number;
  correct: number;
  returned_rows_pct: number;
  false_refusals: number;
  errors: number;
  repaired_ok: number;
  repaired_correct: number;
  must_refuse: number;
  refused_correctly: number;
  refusal_by_layer: Record<string, number>;
  by_category: Record<string, { n: number; correct: number; accuracy_pct: number }>;
  latency_ms: { p50: number | null; p95: number | null; llm_p50: number | null };
};
export type EvalRun = {
  set: string;
  mode: string;
  model: string;
  aggregate: EvalAggregate;
  records: { id: string; question: string; category: string; expect: string; status: string; correct: boolean; reason: string }[];
};

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { ...init, headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) } });
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const j = await r.json();
      if (typeof j.detail === "string") msg = j.detail;
      else if (Array.isArray(j.detail)) msg = j.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch {
      /* not JSON */
    }
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}

export const api = {
  health: () => req<Health>("/api/health"),
  schema: () => req<SchemaInfo>("/api/schema"),
  examples: () => req<{ suggested: string[] }>("/api/examples"),
  query: (question: string, mode: string) => req<Answer>("/api/query", { method: "POST", body: JSON.stringify({ question, mode }) }),
  sql: (sql: string) => req<Answer>("/api/sql", { method: "POST", body: JSON.stringify({ sql }) }),
  history: (status?: string) => req<HistoryRow[]>(`/api/history?limit=200${status ? `&status=${status}` : ""}`),
  entry: (id: number) => req<HistoryEntry>(`/api/history/${id}`),
  stats: () => req<Stats>("/api/stats"),
  evaluation: () => req<Record<string, EvalRun>>("/api/evaluation"),
};

export const csvUrl = (id: number) => `/api/history/${id}/csv`;

export const STATUS_LABEL: Record<string, string> = {
  ok: "Answered",
  refused: "Declined",
  blocked: "Blocked by guard",
  error: "Error",
  no_match: "Not understood",
};
export const STATUS_TAG: Record<string, string> = { ok: "ok", refused: "warn", blocked: "err", error: "err", no_match: "grey" };

export function fmt(v: Cell, col = ""): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "number") {
    const money = /myr|value|amount|balance|outstanding|principal|total|avg|average|sum/i.test(col) && !/count|pct|ratio|rate|share/i.test(col);
    if (Number.isInteger(v) && !money) return v.toLocaleString("en-MY");
    return v.toLocaleString("en-MY", { minimumFractionDigits: money ? 2 : 0, maximumFractionDigits: 2 });
  }
  return String(v);
}

export function compact(v: number): string {
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(1)}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
  if (a >= 1e3) return `${(v / 1e3).toFixed(1)}k`;
  return v.toLocaleString("en-MY", { maximumFractionDigits: 2 });
}
