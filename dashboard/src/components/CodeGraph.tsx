import { useEffect, useState } from "react";
import { GraphPicture } from "./GraphPicture";
import { api, graphApi, type CodeGraph, type Item } from "../api";

const ago = (ts?: string) => {
  if (!ts) return "—";
  const m = Math.round((Date.now() - new Date(ts).getTime()) / 60000);
  return m < 60 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
};

/** Potpie: the code and project-memory graph the agents query before they plan and code. */
export function CodeGraphView() {
  const [g, setG] = useState<CodeGraph | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [items, setItems] = useState<Item[]>([]);
  const [note, setNote] = useState("");
  useEffect(() => { api.items().then(setItems, () => {}); }, []);
  const update = (req: string) => {
    setNote(""); setErr("");
    graphApi.update(req).then((r) => { setNote(r.files ? `Recording ${r.files} changed files from ${req}… this takes a few minutes.` : `${req} has nothing new to record.`); setTimeout(load, 4000); },
      (e: Error) => setErr(e.message));
  };
  const load = () => { setErr(""); graphApi.status().then(setG, (e: Error) => setErr(e.message)); };
  useEffect(load, []);
  const open = () => {
    setBusy(true);
    graphApi.explorer().then((r) => window.open(r.url, "_blank", "noopener"), (e: Error) => setErr(e.message)).finally(() => setBusy(false));
  };
  if (!g) return <div className="page"><h2>Code graph</h2>{err ? <p className="error">{err}</p> : <p className="muted">Asking Potpie…</p>}</div>;
  const issues = Object.entries(g.quality.counts).filter(([, n]) => n > 0);
  return (
    <div className="page graph-page">
      <div className="graph-head">
        <div>
          <h2>Code graph <span className="muted small">· Potpie</span></h2>
          <p className="muted">What the agents look up before they design, plan and code: the repo's modules, decisions,
            preferences, past bugs and infrastructure, stored in Neo4j.</p>
        </div>
        <div className="graph-actions">
          <button className="btn" onClick={load}>Refresh</button>
          <button className="btn primary" disabled={busy || !g.ok} onClick={open}>{busy ? "Opening…" : "Open graph explorer ↗"}</button>
        </div>
      </div>
      {g.error && <p className="error">Potpie did not answer: {g.error}</p>}
      <div className="graph-cards">
        <div className="card"><div className="muted small">Status</div>
          <div className={`fact-chip ${g.ok ? "ok" : "blocked"}`}>{g.ok ? "Running" : "Not ready"}</div>
          <div className="small">daemon {g.daemon_up ? "up" : "down"} · {g.backend || "?"} {g.backend_ready ? "ready" : "not ready"}</div>
        </div>
        <div className="card"><div className="muted small">Facts</div><div className="big">{g.counts.claims ?? "—"}</div>
          <div className="small">{g.counts.entities ?? 0} things · {g.counts.predicates ?? 0} kinds of link</div></div>
        <div className="card"><div className="muted small">Last updated</div><div className="big">{ago(g.freshness.newest)}</div>
          <div className="small">oldest fact {ago(g.freshness.oldest)}</div></div>
        <div className="card"><div className="muted small">Agent lookups</div><div className="big">{g.agent_lookups}</div>
          <div className="small">potpie commands run by agents</div></div>
        <div className="card"><div className="muted small">Graph updates</div>
          <div className="big">{g.update.running ? "Updating…" : g.update.last ? ago(g.update.last.at) : "never"}</div>
          <div className="small">{g.update.running ? `${g.update.running.req}: ${g.update.running.since.slice(0, 7)}..${g.update.running.head.slice(0, 7)}`
            : g.update.last ? (g.update.last.ok ? `${g.update.last.req}: ${g.update.last.summary}` : `failed: ${g.update.last.error}`)
            : "after each agent run"}</div></div>
      </div>
      <GraphPicture />
      <div className="graph-grid">
        <section className="card">
          <h3>Project</h3>
          <dl className="kv">
            <dt>Pot</dt><dd>{g.pot || "—"}</dd>
            <dt>Sources</dt><dd>{g.sources.map((s) => <div key={s}><code>{s}</code></div>)}</dd>
            <dt>Quality</dt><dd>{g.quality.status || "—"}{issues.length ? ": " + issues.map(([k, n]) => `${n} ${k.replace(/_/g, " ")}`).join(", ") : ", no open issues"}</dd>
            <dt>Agent skills</dt><dd>{g.skills_missing.length ? `missing: ${g.skills_missing.join(", ")}` : "installed"}</dd>
          </dl>
          {g.views.length > 0 && <div className="graph-views">{g.views.map((v) => <span key={v} className="chip">{v.replace(/_/g, " ")}</span>)}</div>}
        </section>
        <section className="card">
          <h3>Record built work</h3>
          <p className="muted small">After every agent run, the work item's new changes are read and their services, endpoints,
            datastores, decisions and conventions are added to the graph. You can also do it now:</p>
          <div className="graph-views">{items.map((i) => (
            <button key={i.id} className="btn" disabled={!!g.update.running} onClick={() => update(i.id)}>Update from {i.id}</button>))}</div>
          {note && <p className="small">{note}</p>}
        </section>
        <section className="card">
          <h3>Recent agent lookups</h3>
          {g.recent_lookups.length === 0
            ? <p className="muted">No agent has queried Potpie yet. Agents call <code>potpie resolve</code> and <code>potpie graph read</code> while they work; those calls appear here.</p>
            : <ul className="graph-lookups">{g.recent_lookups.map((l, i) => (
                <li key={i}><span className="muted small">run {l.run}</span><code>{l.command}</code></li>))}</ul>}
        </section>
      </div>
    </div>
  );
}
