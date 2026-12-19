import { useEffect, useState } from "react";
import { clock, homeApi, shortAgent, type Item, type LiveAgent, type Metrics, type SdlcEvent, type TeamLead } from "../api";
import { Kpis } from "./Kpis";
import { LiveAgents } from "./LiveAgents";
import { UsagePanel } from "./UsagePanel";

type Data = { open: (id: string) => void; events: SdlcEvent[]; live: LiveAgent[] };

export function AgentCenter({ live, events, now, open, settings }: Data & { now: number; settings: () => void }) {
  const [roles, setRoles] = useState<TeamLead[]>();
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    homeApi.home().then(home => setRoles(home.team), (e: Error) => setError(e.message));
  }, []);
  const rows = roles?.flatMap(s => s.agents.map(agent => ({ agent, stage: s }))).filter(({ agent, stage }) =>
    [agent.name, agent.model, stage.title, stage.lead].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  return <>
    <div className="ws-heading"><h1>Agent control center</h1><button className="btn" onClick={settings}>Model settings</button></div>
    <LiveAgents live={live} now={now} select={open} />
    <div className="ws-tools"><input type="search" placeholder="Find a role, lead, stage or model" aria-label="Filter agents"
      value={query} onChange={e => setQuery(e.target.value)} /></div>
    {error ? <p className="ws-note bad" role="alert">{error}</p> : !rows ? <p>Loading roles…</p> : !rows.length ? <p>No matching roles.</p>
    : <section className="ws-box">
      <h2>Configured roles</h2><p className="muted">Expand a role to see its responsibilities and recent recorded activity.</p>
      {rows.map(({ agent, stage }) => {
        const assigned = live.filter(a => shortAgent(a.agent) === agent.name);
        const history = events.filter(e => shortAgent(e.agent) === agent.name).slice(-8).reverse();
        return <details className="role-row" key={`${stage.stage}-${agent.name}`}>
          <summary><code>{agent.name}</code><span>{stage.title}</span><small>{agent.model || "Default model"}</small>
            <span className={`ws-badge${assigned.length ? " blue" : ""}`}>{assigned.length ? `${assigned.length} active` : stage.enabled ? "Idle" : "Disabled"}</span>
          </summary>
          <p>{stage.lead} · {agent.does} {agent.when}</p>
          <p>{agent.output}</p>
          {!history.length && <p className="muted">No activity in recent events.</p>}
          {history.map((e,i) => <div className="ws-line" key={i}><small>{clock(e.ts)}</small>
            {e.req && <button className="link" onClick={() => open(e.req!)}>{e.req} {e.task}</button>}
            <span>{e.tool || e.event.replaceAll("_", " ")} · {e.detail}</span></div>)}
        </details>;
      })}
    </section>}
  </>;
}

export function Analytics({ items, metrics, live, version, open, events }: Data & {
  items: Item[]; metrics: Metrics | null; version: number;
}) {
  const builds = items.filter(i => i.checks || i.pr);
  const evaluations = events.filter(e => e.req && ["loop_verified", "gate_rejected", "gate_approved"].includes(e.event)).slice(-12).reverse();
  return <>
    <h1>Delivery analytics</h1>
    <Kpis {...{ items, metrics, live }} />
    <div className="overview">
      <div>
        <section className="ws-box"><h2>Builds and checks</h2>
          <p className="muted">Last recorded results per item. No Jenkins build feed is available.</p>
          {!builds.length && <p>No recorded checks or pull requests.</p>}
          {builds.map(i => <article className="build-row" key={i.id}>
            <button className="link" onClick={() => open(i.id)}>{i.id} · {i.title}</button>
            {i.checks && <p><code>{i.checks.head.slice(0,12)}</code> · {i.checks.passed ? "Passed" : "Failed"} · {i.checks.results.map(r => `${r.name}: ${r.status}`).join(", ")}</p>}
            {i.pr && <p><a href={i.pr.url} target="_blank" rel="noreferrer">PR #{i.pr.number} ↗</a>
              {" "}{Object.entries(i.pr.statuses ?? {}).map(([name,status]) => `${name}: ${status}`).join(", ")}</p>}
          </article>)}
        </section>
        <section className="ws-box"><h2>Evaluation evidence</h2>
          <p className="muted">Recent independent loop verifications and human decisions. There is no separate evaluation scoring service.</p>
          {!evaluations.length && <p>No verdicts in recent events.</p>}
          {evaluations.map((e,i) => <button key={i} className="ws-line" onClick={() => open(e.req!)}>
            <code>{e.req}</code><span>{e.stage} {e.task} · {e.event.replaceAll("_", " ")} {e.by}</span><small>{clock(e.ts)}</small>
          </button>)}
        </section>
      </div>
      <div>
        <section className="ws-box"><h2>Stage duration</h2>
          <p className="muted">Mean elapsed time for completed stages</p>
          {metrics?.stage_minutes.filter(s => s.count > 0).map(s => <div className="ws-line" key={s.stage}>
            {s.title}<small>{s.count} recorded</small><b>{s.avg} min</b></div>)}
          {!metrics?.stage_minutes.some(s => s.count > 0) && <p>No completed stages recorded.</p>}
        </section>
        <UsagePanel id={null} version={version} />
      </div>
    </div>
  </>;
}
