import { useEffect, useState } from "react";
import { homeApi, jiraApi, type Home, type Item, type JiraStatus, type Story } from "../api";

export function JiraInbox({ reference, items, open, settings, manual }: {
  reference: string; items: Item[]; open: (id: string, message?: string) => void;
  settings: () => void; manual: () => void;
}) {
  const [status, setStatus] = useState<JiraStatus>();
  const [plans, setPlans] = useState<Home["work_types"]>([]);
  const [stories, setStories] = useState<Story[]>([]);
  const [selected, select] = useState("");
  const [query, setQuery] = useState(/^https?:\/\//i.test(reference) ? reference.split(/[?#]/)[0] : reference);
  const [filter, setFilter] = useState("");
  const [scope, setScope] = useState("All");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [limited, setLimited] = useState(false);
  const [existing, setExisting] = useState("");
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let active = true;
    setLoading(true); setError(""); setStories([]); setExisting(""); setLimited(false);
    async function load() {
      const config = await jiraApi.status();
      if (!active) return;
      setStatus(config);
      const key = query.toUpperCase();
      if (/^[A-Z][A-Z0-9_]*-\d+$/.test(key) && config.imported[key]) {
        setExisting(config.imported[key]);
        return;
      }
      if (!config.enabled || !config.jql || !config.base_url || !config.credentials) return;
      const [result, home] = await Promise.all([jiraApi.inbox(query), homeApi.home()]);
      if (!active) return;
      setPlans(home.work_types);
      setExisting(result.existing ?? "");
      setStories(result.stories);
      setLimited(!!result.limited);
      select(result.stories[0]?.key ?? "");
    }
    load().catch((e: Error) => { if (active) setError(e.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [query, reload]);
  const linked = (story: Story) => story.req || items.find(i => i.jira?.key === story.key)?.id;
  const rows = stories.filter(s => (scope === "All" || !!linked(s) === (scope === "Imported"))
    && [s.key, s.title, s.status, s.assignee, s.kind, s.priority].join(" ").toLowerCase().includes(filter.trim().toLowerCase()));
  const story = rows.find(s => s.key === selected) ?? rows[0];
  const req = story && linked(story);
  const plan = plans.find(w => w.name === story?.type)?.plan ?? [];
  async function submit(run: boolean) {
    if (busy || !story || req) return;
    setBusy(true); setError("");
    try {
      const result = await jiraApi.importStory(story, run);
      open(result.req, result.run_error ? `Imported, but agents did not start: ${result.run_error}`
        : result.existing ? "This story had already been imported. No new run was started." : undefined);
    } catch (e) {
      setError((e as Error).message);
    } finally { setBusy(false); }
  }
  const disconnected = !existing && status && (!status.enabled || !status.jql || !status.base_url || !status.credentials);
  return <>
    <div className="ws-heading"><h1>Jira inbox</h1>
      <button className="btn" disabled={loading || busy} onClick={() => setReload(n => n + 1)}>Refresh</button></div>
    {error && <p role="alert" className="ws-note bad">{error}</p>}
    {query && <p className="ws-note"><button className="link" disabled={busy} onClick={() => setQuery("")}>← All matching stories</button></p>}
    {loading ? <p role="status">Loading Jira stories…</p> : disconnected ? <section className="ws-box">
      <h2>Connect Jira to browse stories</h2>
      <p>Set <code>integrations.tracker: jira</code> and the Jira base URL and JQL in sdlc.config.yaml. Add credentials in Connectors.</p>
      <button className="btn primary" onClick={settings}>Open connectors</button>{" "}
      <button className="btn" onClick={manual}>Start without Jira</button>
    </section> : existing ? <div className="ws-box"><h2>Already imported</h2>
      <p>This story has a work item. Review its current stage before continuing.</p>
      <button className="btn primary" onClick={() => open(existing)}>Open {existing} →</button></div>
    : status && (!error || stories.length > 0) && <>
      <details className="ws-query"><summary>Configured query · {stories.length}{limited ? "+" : ""} stories
        {status.poll_minutes > 0 ? ` · polls every ${status.poll_minutes} min${status.auto_start ? " · automatic starts enabled" : ""}` : " · manual import"}</summary>
        <code>{status.jql}</code></details>
      <div className="jira-layout">
        <section className="story-list" aria-label="Jira stories">
          <div className="ws-tools">
            <input type="search" aria-label="Filter Jira stories" placeholder="Filter stories…" value={filter}
              disabled={busy} onChange={e => setFilter(e.target.value)} />
            <select value={scope} aria-label="Import status" disabled={busy} onChange={e => setScope(e.target.value)}>
              {["All", "New", "Imported"].map(s => <option key={s}>{s}</option>)}</select>
          </div>
          {limited && <p className="muted">Showing the first 100. Enter an exact key on Home to find another story.</p>}
          {!rows.length && !error && <p className="empty">{stories.length ? "No stories match these filters." : "No stories match the configured Jira query."}</p>}
          {rows.map(s => <button key={s.key} aria-pressed={story.key === s.key} className="story-row" disabled={busy} onClick={() => select(s.key)}>
            <span><code>{s.key}</code><small>{linked(s) || s.status}</small></span>
            <strong>{s.title}</strong><small>{s.kind} · {s.assignee || "Unassigned"}</small></button>)}
        </section>
        {story && <section className="story-preview" aria-label="Story review">
          <div className="ws-heading"><code>{story.key}</code><span className="ws-badge">{story.status}</span></div>
          <h2>{story.title}</h2>
          <p className="muted">{[story.kind, story.priority, story.assignee || "Unassigned"].filter(Boolean).join(" · ")}</p>
          <div className="story-text">{story.description || "No description supplied."}
            {story.description.length === 8000 && <p>Preview limited to 8,000 characters.</p>}</div>
          {req ? <><p>Already imported. Open the work item to continue or review it.</p>
            <button className="btn primary" onClick={() => open(req)}>Open {req} →</button></> : <>
            <h3>Review workflow · {story.type}</h3>
            <ol className="plan-track">{plan.map(s => <li key={s.stage}><b>{s.title}</b>{s.note && ` · ${s.note}`}
              <span>{!s.automated ? "Manual" : s.gate.length ? `Approval: ${s.gate.join(", ")}` : `${s.agents.length} roles`}</span></li>)}</ol>
            <p className="muted">Import creates one local item. Starting agents may incur costs and stops at the next human gate.</p>
            {error && <p className="ws-note bad">Refresh the inbox before trying again.</p>}
            <div className="ws-actions"><button className="btn" disabled={busy || !!error} onClick={() => submit(false)}>Import only</button>
              <button className="btn primary" disabled={busy || !!error || !plan.length} onClick={() => submit(true)}>{busy ? "Importing…" : "Import & start agents →"}</button></div>
          </>}
        </section>}
      </div>
    </>}
  </>;
}
