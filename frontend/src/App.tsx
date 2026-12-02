import { useCallback, useEffect, useState } from "react";
import { api, type Health } from "./api";
import { About } from "./pages/About";
import { Ask } from "./pages/Ask";
import { Evaluation } from "./pages/Evaluation";
import { History } from "./pages/History";
import { Monitoring } from "./pages/Monitoring";
import { Schema } from "./pages/Schema";

function useHash() {
  const [hash, setHash] = useState(window.location.hash || "#/ask");
  useEffect(() => {
    const on = () => setHash(window.location.hash || "#/ask");
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const navigate = useCallback((h: string) => {
    window.location.hash = h;
  }, []);
  return [hash, navigate] as const;
}

export default function App() {
  const [hash, navigate] = useHash();
  const [health, setHealth] = useState<Health | null>(null);
  useEffect(() => {
    api.health().then(setHealth).catch(() => undefined);
  }, []);
  const [path, query] = hash.slice(1).split("?");
  const params = new URLSearchParams(query ?? "");
  const parts = path.split("/").filter(Boolean);
  let page: React.ReactNode;
  if (parts[0] === "history") page = <History navigate={navigate} />;
  else if (parts[0] === "schema") page = <Schema />;
  else if (parts[0] === "monitoring") page = <Monitoring />;
  else if (parts[0] === "evaluation") page = <Evaluation />;
  else if (parts[0] === "about") page = <About health={health} />;
  else page = <Ask key={params.get("id") ?? params.get("q") ?? "new"} health={health} openId={params.get("id")} preset={params.get("q")} />;
  const nav = (h: string, label: string) => (
    <a href={h} className={hash.startsWith(h) ? "active" : ""}>{label}</a>
  );
  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <a href="#/ask" className="brand">
            <img src="/favicon.svg" width={28} height={28} alt="" />
            <span>
              BankQuery AI
              <small>Natural-language banking analytics</small>
            </span>
          </a>
          <nav className="nav">
            {nav("#/ask", "Ask")}
            {nav("#/history", "History")}
            {nav("#/schema", "Data")}
            {nav("#/monitoring", "Monitoring")}
            {nav("#/evaluation", "Evaluation")}
            {nav("#/about", "How it works")}
          </nav>
          {health && (
            <span className="writer-pill" title={health.llm_reason}>
              SQL generation: {health.llm}
            </span>
          )}
        </div>
      </header>
      <div className="synthetic">Synthetic data only · a fictional corporate bank · queries are validated and run read-only</div>
      <main>{page}</main>
      <footer>{health?.disclaimer}</footer>
    </>
  );
}
