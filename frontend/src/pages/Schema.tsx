import { useEffect, useState } from "react";
import { api, type SchemaInfo } from "../api";

export function Schema() {
  const [s, setS] = useState<SchemaInfo | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api.schema().then(setS).catch((e: Error) => setErr(e.message));
  }, []);
  if (err) return <div className="notice err">{err}</div>;
  if (!s) return <div className="empty">Loading…</div>;
  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Data</h1>
          <p>
            A synthetic corporate bank: Malaysian business customers, their accounts, 23 months of transactions in MYR, and loans.
            Every name and figure is generated. This is the schema the language model sees; the validator allows only these tables
            and columns.
          </p>
        </div>
      </div>
      <div className="schema-grid">
        {s.tables.map((t) => (
          <div className="card" key={t.name}>
            <div className="card-h">
              <h2 className="mono">{t.name}</h2>
              <span className="tag grey">{t.rows?.toLocaleString() ?? "?"} rows</span>
            </div>
            <div className="card-b small muted">{t.description}</div>
            <table>
              <tbody>
                {t.columns.map((c) => (
                  <tr key={c.name}>
                    <td className="mono" style={{ whiteSpace: "nowrap" }}>
                      {c.name}
                    </td>
                    <td className="mono muted">{c.type}</td>
                    <td>
                      {c.description}
                      {c.values.length > 0 && <div className="vals">{c.values.join(" · ")}</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
        {s.restricted_tables.map((t) => (
          <div className="card locked" key={t}>
            <div className="card-h">
              <h2 className="mono">{t}</h2>
              <span className="tag err">restricted</span>
            </div>
            <div className="card-b small">
              Contact persons, phone numbers and email addresses (synthetic). The table exists in the database so the restriction can be
              tested, but it is not in the model's schema, the validator rejects any query that names it, and the SQLite authorizer
              denies reads of it even if the validator were bypassed.
            </div>
          </div>
        ))}
      </div>
      <div className="grid2" style={{ marginTop: 16 }}>
        <div className="card">
          <div className="card-h">
            <h2>Business definitions given to the model</h2>
          </div>
          <div className="card-b">
            <ul className="plain small">
              {s.glossary.map((g) => (
                <li key={g}>{g}</li>
              ))}
            </ul>
          </div>
        </div>
        <div className="card">
          <div className="card-h">
            <h2>SQL functions the validator allows</h2>
          </div>
          <div className="card-b mono small">{s.allowed_functions.join(", ")}</div>
        </div>
      </div>
    </div>
  );
}
