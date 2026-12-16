import { useEffect, useState } from "react";
import { api, jiraApi, type Effort, type JiraStatus, typeOf, usd, type Item, type Metrics, type Project } from "../api";
import { StatusBadge, TypeBadge } from "./Status";

const SHORT: Record<string, string> = {
  requirements: "Req", design: "Design", planning: "Plan", development: "Dev", cicd: "CI/CD",
  qa: "QA", release: "Release", production: "Prod", monitoring: "Monitor",
};

const hrs = (h: number) => (h > 0 && h < 0.1 ? "<0.1 h" : h < 10 ? `${h.toFixed(1)} h` : `${Math.round(h)} h`);

function AiCell({ e }: { e?: Effort }) {
  if (!e?.ai) return <span className="muted" title="No agent has worked on this yet">–</span>;
  const { cost_usd, hours, runs, estimated } = e.ai;
  return (
    <span className="effort" title={`${runs} agent run${runs === 1 ? "" : "s"}, ${hrs(hours)} of agent working time (waiting for a person is not counted). `
      + (estimated ? "Part of the cost is estimated from tokens, because some runs reported no total." : "Cost as reported by Claude Code.")}>
      <b>{estimated ? "~" : ""}{usd(cost_usd)}</b><span className="muted small">{hrs(hours)}</span>
    </span>
  );
}

function HumanCell({ e }: { e?: Effort }) {
  if (!e?.human) return <span className="muted" title="Estimated once the requirements are written">–</span>;
  const { hours, done_hours, basis, rough, parts } = e.human;
  return (
    <span className="effort" title={`Estimate for one backend engineer with 3–5 years of experience, not a measurement.\nBased on ${basis}.\n`
      + parts.map((p) => `${p.stage}: ${p.hours} h`).join("\n")}>
      <b>~{hrs(hours)}</b>
      <span className="muted small">{done_hours >= hours ? "all done" : done_hours > 0 ? `${hrs(done_hours)} done` : rough ? "rough" : "not started"}</span>
    </span>
  );
}

export function Pipeline({ items, project, metrics, selected, select }: {
  items: Item[]; project: Project | null; metrics: Metrics | null; selected: string | null; select: (id: string) => void;
}) {
  // only the stages agents actually work in here (switched on, with agents); production is shown as "Go live"
  const stages = (project?.stages ?? []).filter((s) => s.enabled !== false && s.automated && s.agents.length > 0);
  const goLive = (it: Item) => {
    if (it.stages.release?.status !== "approved") return null;
    const prod = (it.deployments ?? []).filter((d) => d.ok && /^(prod|production|live)$/i.test(d.env));
    return prod.length ? { live: true, version: prod[prod.length - 1].version } : { live: false };
  };
  const [type, setType] = useState<string>("all");
  const [effort, setEffort] = useState<Record<string, Effort>>({});
  useEffect(() => { api.effort().then(setEffort, () => {}); }, [items]);
  const [jira, setJira] = useState<JiraStatus | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [syncMsg, setSyncMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [, tick] = useState(0);
  const loadJira = () => jiraApi.status().then(setJira, () => setJira(null));
  useEffect(() => {
    loadJira();
    const t = setInterval(() => { loadJira(); tick((n) => n + 1); }, 30000);
    return () => clearInterval(t);
  }, []);
  const syncNow = async () => {
    if (!window.confirm("Import a batch of new stories from the configured Jira query? Use Jira inbox to review just one.")) return;
    setSyncing(true); setSyncMsg(null);
    try {
      const r = await jiraApi.sync();
      const n = r.imported.length;
      setSyncMsg({ ok: true, text: n ? `${n} new stor${n === 1 ? "y" : "ies"} added: ${r.imported.map((i) => i.key).join(", ")}`
        : `Up to date: ${r.matched} matching stor${r.matched === 1 ? "y" : "ies"} in Jira, all already here` });
    } catch (e) {
      setSyncMsg({ ok: false, text: String((e as Error).message || e) });
    }
    setSyncing(false); loadJira();
  };
  const ago = (ts?: string) => {
    if (!ts) return "never";
    const m = Math.round((Date.now() - new Date(ts).getTime()) / 60000);
    return m < 1 ? "just now" : m < 60 ? `${m} min ago` : `${Math.round(m / 60)} h ago`;
  };
  const shown = type === "all" ? items : items.filter((i) => typeOf(i) === type);
  const types = (project?.work_types ?? []).filter((w) => items.some((i) => typeOf(i) === w.name));
  const cycle = (name: string) => {
    const m = metrics?.by_type.find((t) => t.type === name);
    return m ? `${m.open} open, ${m.done} done${m.avg_cycle_h != null ? `, ${m.avg_cycle_h} h average from created to done` : ""}` : "";
  };
  return (
    <section className="panel">
      <h2>
        Pipeline <span className="count">{shown.length}</span>
        {types.length > 1 && (
          <span className="type-filter">
            <button className={type === "all" ? "on" : ""} onClick={() => setType("all")}>All</button>
            {types.map((w) => (
              <button key={w.name} className={type === w.name ? "on" : ""} title={cycle(w.name)} onClick={() => setType(w.name)}>
                {w.title} {items.filter((i) => typeOf(i) === w.name).length}
              </button>
            ))}
          </span>
        )}
        {jira?.enabled && (
          <span className="jira-sync">
            <span className={`muted small ${jira.last?.error ? "jira-err" : ""}`} title={jira.last?.error || jira.jql || ""}>
              Jira {jira.last?.error ? "sync failed" : "synced"} {ago(jira.last?.at)} · {jira.poll_minutes > 0 ? `every ${jira.poll_minutes} min` : "manual"}
            </span>
            <button className="btn small" disabled={syncing} onClick={syncNow} title="Fetch new Jira stories now">
              {syncing ? "Importing…" : "Import batch"}
            </button>
          </span>
        )}
      </h2>
      {syncMsg && <div className={`jira-msg small ${syncMsg.ok ? "" : "jira-err"}`} onClick={() => setSyncMsg(null)}>{syncMsg.text}</div>}
      {items.length === 0 ? (
        <div className="empty">
          No work items yet. Run <code>/sdlc-new "title"</code> in Claude Code.
        </div>
      ) : (
        <div className="scroll-x">
          <table className="pipe">
            <thead>
              <tr>
                <th style={{ paddingLeft: 14 }}>Item</th>
                <th>Type</th>
                <th>Title</th>
                {stages.map((s) => (
                  <th key={s.name} className={s.enabled === false ? "off" : ""} title={`${s.title}: ${s.purpose}`}>
                    {SHORT[s.name] ?? s.title}
                  </th>
                ))}
                <th title="Merged, deployed and recorded by a person after the Release approval">Go live</th>
                <th title="What the agents have used so far: cost and working time">AI usage</th>
                <th title="Estimated hours for one backend engineer with 3–5 years of experience to do the same work">Human effort</th>
              </tr>
            </thead>
            <tbody>
              {[...shown].reverse().map((it) => (
                <tr key={it.id} className={it.id === selected ? "sel" : ""} onClick={() => select(it.id)}>
                  <td className="id" style={{ paddingLeft: 14 }}><button className="link mono" aria-label={`Open ${it.id}`}>{it.id}</button></td>
                  <td><TypeBadge type={typeOf(it)} /></td>
                  <td className="t" title={it.title}>{it.title}</td>
                  {stages.map((s) => {
                    const st = it.stages[s.name];
                    let text: string | undefined;
                    if (s.name === "development" && it.tasks.length && st.status === "in_progress") {
                      text = `${it.tasks.filter((t) => t.status === "done").length}/${it.tasks.length}`;
                    }
                    return (
                      <td key={s.name} className={s.enabled === false ? "off" : ""}>
                        <StatusBadge status={st.status} text={text} compact />
                      </td>
                    );
                  })}
                  <td>
                    {(() => {
                      const g = goLive(it);
                      return !g ? <span className="golive-cell none" title="After the Release approval">–</span>
                        : g.live ? <span className="golive-cell live" title="Live in production">✓ Live{g.version ? ` ${g.version}` : ""}</span>
                        : <span className="golive-cell ready" title="Ready to go live: a person merges, deploys and records it">🚀 Ready</span>;
                    })()}
                  </td>
                  <td><AiCell e={effort[it.id]} /></td>
                  <td><HumanCell e={effort[it.id]} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
