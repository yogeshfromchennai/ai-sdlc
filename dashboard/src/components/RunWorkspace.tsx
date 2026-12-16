import { useEffect, useRef, useState } from "react";
import { agentTitle, api, clock, shortAgent, usd, type Effort, type ItemDetail, type SdlcEvent } from "../api";
import { LiveChanges } from "./LiveChanges";
import { projectPath } from "./LiveCodeGraph";
import { InspectRun } from "./InspectRun";
import type { RunSection } from "../api";

const text = (v: string) => v.replaceAll("_", " ");
const edits = new Set(["Edit", "Write", "MultiEdit", "NotebookEdit"]);
const tabs = ["Activity", "Canvas", "Context", "Impact", "Tasks", "Evidence"] as const;

function recordedEffort(ai?: Effort["ai"]) {
  if (!ai) return "No recorded AI effort";
  const cost = ai.cost_usd > 0 ? `${ai.estimated ? "~" : ""}${usd(ai.cost_usd)}` : "No cost recorded";
  const duration = ai.hours > 0 ? `${ai.hours.toFixed(2)} agent h` : `${ai.runs} agent run${ai.runs === 1 ? "" : "s"}`;
  return `${cost} · ${duration}`;
}

export function StageTrack({ item }: { item: ItemDetail }) {
  const current = useRef<HTMLLIElement>(null);
  useEffect(() => {
    const node = current.current;
    if (node?.parentElement) node.parentElement.scrollLeft = node.offsetLeft - 24;
  }, [item.current_stage]);
  return <ol className="stage-track" aria-label="Stage progress">{item.flow?.map(s =>
    <li key={s.stage} className={s.status} ref={s.stage === item.current_stage ? current : undefined}
      aria-current={s.stage === item.current_stage ? "step" : undefined} title={`${s.title}: ${text(s.status)}`}>
      <span aria-hidden="true">{s.status === "approved" ? "✓" : s.status === "skipped" ? "−" : s.status === "awaiting_approval" ? "!" : ""}</span>
      {s.title}<span className="sr-only">: {text(s.status)}</span>
    </li>)}</ol>;
}

function Evidence({ item, openFile }: { item: ItemDetail; openFile: (path: string) => void }) {
  const paths = [...new Set(Object.values(item.stages).flatMap(s => s.artifacts))];
  return <div className="run-evidence">
    <h3>Tests and checks</h3>
    {item.checks ? <><code>{item.checks.head.slice(0, 12)}</code> · {item.checks.passed ? "Passed" : "Failed"}
      {item.checks.results.map((r, i) => <p key={i}>{r.name} · {r.status}</p>)}</> : <p>No recorded results.</p>}
    <h3>Pull request</h3>
    {item.pr ? <><a href={item.pr.url} target="_blank" rel="noreferrer">#{item.pr.number} · {item.pr.head} ↗</a>
      {Object.entries(item.pr.statuses ?? {}).map(([k,v]) => <p key={k}>{k} · {v}</p>)}</> : <p>No PR recorded.</p>}
    <h3>Artifacts</h3>
    {!paths.length && <p>No files recorded.</p>}
    {paths.map(path => <button className="link" key={path} onClick={() => openFile(path)}>{path}</button>)}
    <h3>Decisions</h3>
    {item.flow?.map(s => {
      const st = item.stages[s.stage];
      return <div key={s.stage}>{st.decision && <p>{s.title} · {st.decision.result} by {st.decision.by} {st.decision.comment}</p>}
        {st.feedback.map((f,i) => <p key={i}>{s.title} · {f.by}: {f.comment}</p>)}
        {st.status === "awaiting_approval" && <p>{s.title} awaits {st.gate.join(", ")}</p>}</div>;
    })}
    {!Object.values(item.stages).some(s => s.decision || s.feedback.length || s.status === "awaiting_approval") && <p>No decisions recorded.</p>}
  </div>;
}

export function RunWorkspace({ item, version, openFile, section }: {
  section: RunSection;
  item: ItemDetail; version: number; openFile: (path: string) => void;
}) {
  const [tab, setTab] = useState<typeof tabs[number]>(tabs.find(t => t.toLowerCase() === section) ?? "Activity");
  const inspecting = tab === "Canvas" || tab === "Context";
  function activate(next: typeof tabs[number]) {
    setTab(next);
  }
  const [events, setEvents] = useState<SdlcEvent[]>([]);
  const [effort, setEffort] = useState<Effort>();
  const [error, setError] = useState("");
  const [effortError, setEffortError] = useState("");
  const [width, setWidth] = useState(30);
  const [agent, filter] = useState("");
  const split = useRef<HTMLDivElement>(null);
  const clamp = (n: number) => setWidth(Math.max(23, Math.min(53, Math.round(n))));
  useEffect(() => {
    let active = true;
    if (!inspecting) api.events(2000, item.id).then(rows => { if (active) { setEvents(rows); setError(""); } },
      (e: Error) => { if (active) setError(e.message); });
    api.effort().then(rows => { if (active) { setEffort(rows[item.id]); setEffortError(""); } },
      (e: Error) => { if (active) setEffortError(e.message); });
    return () => { active = false; };
  }, [item.id, version, inspecting]);
  const loop = item.loop;
  const files = new Set(events.filter(e => e.event === "tool_use" && edits.has(e.tool ?? "") && e.detail).map(e => projectPath(e.detail!)));
  const feed = events.filter(e => (!agent || shortAgent(e.agent) === agent) && e.event !== "session_idle").slice(-120).reverse();
  const current = item.flow?.find(s => s.stage === item.current_stage);
  return <div className="run-workspace">
    <div className="run-strip">
      <strong>{item.run || item.agents_active ? "Running" : item.latest_run?.status === "paused" ? "Paused" :
        current?.status === "awaiting_approval" ? "Awaiting approval" : item.status === "done" ? "Complete" : "Not running"}</strong>
      <span>{current?.title ?? "Workflow"}{current && ` · ${current.lead}`}</span>
      {item.run && <code>{item.run.id}</code>}
      <span className="spacer" />
      <span>{effortError || recordedEffort(effort?.ai)}</span>
      {effort?.human && <span>Human estimate: {effort.human.hours} h</span>}
    </div>
    {loop && <div className="run-strip"><b>Development loop</b>
      <span>{loop.unavailable ? "Checkpoint unavailable" : loop.iterations == null ? "No checkpoint" : `${loop.iterations} / ${loop.max_iterations} iterations`}</span>
      <span>{loop.max_attempts} attempts per task · {loop.max_run_minutes} min limit</span>
      {Object.entries(loop.reasons ?? {}).map(([id, reason]) => <span key={id}>{id} last failure: {text(reason)}</span>)}
    </div>}
    <div className={`run-split${inspecting ? " inspecting" : ""}`} ref={split} style={{ gridTemplateColumns: `${width}% 10px minmax(0,1fr)` }}>
      {!inspecting && <>
      <section className="run-tree" aria-label="Execution tree">
        <h2>Execution</h2>
        {item.flow?.map(s => <details key={`${s.stage}-${s.stage === item.current_stage}`} open={s.stage === item.current_stage}>
          <summary><span>{s.title}</span><small>{text(s.status)}</small></summary>
          <p>{s.lead}{s.gate.length ? ` · ${s.gate.join(", ")}` : ""}</p>
          {[...s.agents, ...s.extra].map((a, i) => <button key={i} aria-pressed={agent === shortAgent(a.name)}
            onClick={() => { filter(agent === shortAgent(a.name) ? "" : shortAgent(a.name)); activate("Activity"); }}>
            <i className={a.status} /><span>{agentTitle(a.name)}</span><small>{a.status}{a.runs > 1 ? ` ×${a.runs}` : ""}</small>
          </button>)}
        </details>)}
      </section>
      <div className="run-divider" role="separator" aria-label="Resize execution pane" aria-orientation="vertical" tabIndex={0}
        aria-valuenow={width} aria-valuemin={23} aria-valuemax={53}
        onKeyDown={e => {
          if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); clamp(width + (e.key === "ArrowRight" ? 2 : -2)); }
        }}
        onPointerDown={e => e.currentTarget.setPointerCapture(e.pointerId)}
        onPointerMove={e => {
          if (!e.currentTarget.hasPointerCapture(e.pointerId) || !split.current) return;
          const rect = split.current.getBoundingClientRect();
          clamp(100 * (e.clientX - rect.left) / rect.width);
        }} />
      </>}
      <section className="run-log" aria-label="Run details">
        <div className="run-tabs">{tabs.map(t => <button key={t} aria-pressed={t === tab} onClick={() => activate(t)}>{t}
          {t === "Impact" && !error && !inspecting && ` (${files.size})`}{t === "Tasks" && ` (${item.tasks.length})`}</button>)}</div>
        {!inspecting && error && <p role="alert" className="ws-note bad">{error}</p>}
        {inspecting && <InspectRun item={item} version={version} canvas={tab === "Canvas"} />}
        {tab === "Activity" && <>
          {agent && <button className="btn" onClick={() => filter("")}>{agentTitle(agent)} ×</button>}
          {!feed.length && !error && <p className="empty">No events recorded{agent ? " for this role" : ""}.</p>}
          {feed.map((e, i) => <article key={`${e.ts}-${i}`} className="run-event">
            <time dateTime={e.ts}>{clock(e.ts)}</time>
            <div><strong>{e.agent ? agentTitle(e.agent) : e.by || e.source}</strong> {e.task && <code>{e.task}</code>}
              <span>{e.tool || text(e.event)}</span>
              {e.detail && <p>{edits.has(e.tool ?? "") ? projectPath(e.detail) : e.detail}</p>}</div>
          </article>)}
        </>}
        {tab === "Impact" && <><p className="muted">Observed edits in the latest 2,000 events, not a dependency analysis.</p>
          <LiveChanges req={item.id} version={version} events={events} /></>}
        {tab === "Tasks" && <div className="run-evidence">
          {!item.tasks.length && <p>No tasks planned yet.</p>}
          {item.tasks.map(t => <article key={t.id}><h3>{t.id} · {t.title}</h3>
            <p>{text(t.status)} · {t.attempts}{loop && ` / ${loop.max_attempts}`} attempts</p>
            {!!t.deps.length && <p>Depends on {t.deps.join(", ")}</p>}
            {loop?.reasons?.[t.id] && <p>Last failure: {text(loop.reasons[t.id])}</p>}
            {t.acceptance.map((a,i) => <p key={i}>{a}</p>)}</article>)}
        </div>}
        {tab === "Evidence" && <Evidence item={item} openFile={openFile} />}
      </section>
    </div>
  </div>;
}
