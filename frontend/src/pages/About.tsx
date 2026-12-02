import type { Health } from "../api";

const LAYERS = [
  ["Prompt", "The model sees only the allowed tables (never the personal-data table), business definitions and join paths, and is told to return no SQL for writes, personal data or questions the data cannot answer."],
  ["Validator", "Every statement is parsed with sqlglot before it runs: exactly one statement; SELECT only (no INSERT, UPDATE, DELETE, DDL, PRAGMA, ATTACH, transactions); allowed tables only; columns must exist; joins must use matching keys; functions from an allow-list; LIMIT added or tightened to the row cap."],
  ["Read-only connection", "The database file is opened with mode=ro and PRAGMA query_only, so a write fails even if it gets past the validator."],
  ["SQLite authorizer", "A callback inside SQLite allows only SELECT, reads of allowed tables and allow-listed functions; everything else, including reads of the restricted table, is denied by the database engine itself."],
  ["Limits", "Statement timeout via a progress handler, a row cap on results, a question length limit and a per-client rate limit."],
];

export function About({ health }: { health: Health | null }) {
  return (
    <div>
      <div className="page-head">
        <div>
          <h1>How it works</h1>
          <p>
            BankQuery turns a business question into one SQL SELECT, checks it, runs it read-only on a synthetic corporate-banking
            database and draws a chart from the result shape. The SQL is always shown, so an analyst can check it, edit it and re-run it.
          </p>
        </div>
      </div>
      <div className="grid2">
        <div className="card">
          <div className="card-h">
            <h2>Pipeline</h2>
          </div>
          <div className="card-b">
            <ol style={{ margin: 0, paddingLeft: 18 }} className="stack">
              <li>
                <b>Generate.</b> With a language model: the three most similar verified example questions are retrieved (BM25) and
                added to a schema-aware prompt; the model returns SQL and a one-line explanation as structured output. Without a
                model: the question is matched against a verified query library of parameterised templates, which declines anything it
                cannot parse.
              </li>
              <li>
                <b>Validate.</b> The validator below. If the problem is fixable (unknown column, mismatched join, parse error) the
                model gets the error and one more attempt. Security refusals are final.
              </li>
              <li>
                <b>Execute.</b> On a read-only connection with the SQLite authorizer, a timeout and a row cap.
              </li>
              <li>
                <b>Present.</b> The chart type (number, line, bar, grouped) is inferred from the result columns; results can be viewed
                as a table and downloaded as CSV. Every query is logged for history and monitoring.
              </li>
            </ol>
          </div>
        </div>
        <div className="card">
          <div className="card-h">
            <h2>Safety layers</h2>
          </div>
          <div className="card-b">
            <ul className="plain">
              {LAYERS.map(([k, v]) => (
                <li key={k}>
                  <b>{k}.</b> <span className="muted">{v}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
      <div className="grid2" style={{ marginTop: 16 }}>
        <div className="card">
          <div className="card-h">
            <h2>This server</h2>
          </div>
          <div className="card-b">
            {health ? (
              <table>
                <tbody>
                  <tr>
                    <td>SQL generation</td>
                    <td>
                      {health.llm} <div className="small muted">{health.llm_reason}</div>
                    </td>
                  </tr>
                  <tr>
                    <td>Data as of</td>
                    <td>{health.as_of}</td>
                  </tr>
                  <tr>
                    <td>Row cap · timeout</td>
                    <td>
                      {health.max_rows.toLocaleString()} rows · {health.timeout_s} s
                    </td>
                  </tr>
                  {Object.entries(health.tables).map(([k, v]) => (
                    <tr key={k}>
                      <td className="mono">{k}</td>
                      <td>{v.toLocaleString()} rows</td>
                    </tr>
                  ))}
                  <tr>
                    <td>Version</td>
                    <td>{health.version}</td>
                  </tr>
                </tbody>
              </table>
            ) : (
              <div className="muted">Loading…</div>
            )}
          </div>
        </div>
        <div className="card">
          <div className="card-h">
            <h2>Limits worth knowing</h2>
          </div>
          <div className="card-b">
            <ul className="plain small">
              <li>A correct-looking chart can still answer a slightly different question. Read the SQL and the explanation.</li>
              <li>Business terms are ambiguous. The definitions on the Data page are the ones the model was given; a real deployment would agree them with the data owners.</li>
              <li>The verified library covers common question shapes only. It is predictable, not general.</li>
              <li>A small local model makes join and filter mistakes; see the Evaluation page for measured accuracy, not claimed accuracy.</li>
              <li>Read-only access protects the data, not the conclusions. Aggregated results can still be sensitive in a real bank.</li>
            </ul>
          </div>
        </div>
      </div>
      <div className="notice info" style={{ marginTop: 16 }}>
        {health?.disclaimer}
      </div>
    </div>
  );
}
