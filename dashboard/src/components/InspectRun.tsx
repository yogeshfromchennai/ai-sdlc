import { useEffect, useRef, useState } from "react";
import { agentTitle, factoryApi, type ContextReference, type ItemContext, type ItemDetail, type Observation } from "../api";
import { TaskDag } from "./TaskDag";

type Data = { item: ItemDetail; data: ItemContext };
const words = (s: string) => s.replaceAll("_", " ");
const unique = (paths: string[]) => [...new Set(paths)];
const stamp = (at: string | null) => at ? new Date(at).toLocaleString(undefined, {
  day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
}) : "Time unknown";
function duration(start?: string | null, end?: string | null) {
  const seconds = start && end ? Math.round((Date.parse(end) - Date.parse(start)) / 1000) : NaN;
  return seconds >= 0 ? `${Math.floor(seconds / 60)}m ${seconds % 60}s` : "";
}

function Meter({ rows }: { rows: Observation[] }) {
  const sum = (key: "tokens" | "cost_usd" | "estimate" | "credits") => rows.reduce((n, r) => n + (r[key] ?? 0), 0);
  const fields = [
    rows.some(r => r.tokens != null) && `${sum("tokens").toLocaleString()} recorded tokens`,
    rows.some(r => r.cost_usd != null) && `$${sum("cost_usd").toFixed(4)} metered`,
    rows.some(r => r.estimate != null) && `$${sum("estimate").toFixed(4)} estimated for priced tokens`,
    rows.some(r => r.credits != null) && `${sum("credits").toFixed(2)} credits`,
  ].filter(Boolean);
  return <>{fields.join(" · ") || "Usage not recorded"}</>;
}

function Paths({ paths }: { paths: string[] }) {
  return paths.length ? <>{unique(paths).map(p => <code key={p}>{p}</code>)}</> : <>None recorded</>;
}

function Canvas({ item, data }: Data) {
  const flow = item.flow ?? [];
  const [stage, setStage] = useState(item.current_stage ?? flow.at(-1)?.stage);
  const [agent, setAgent] = useState("");
  const [task, setTask] = useState("");
  const [timeline, showTime] = useState(false);
  const [eventIndex, setEventIndex] = useState<number>();
  const event = eventIndex == null ? undefined : data.events.find(r => r.index === eventIndex);
  const current = flow.find(s => s.stage === stage) ?? flow[0];
  const st = item.stages[current.stage];
  const focus = item.tasks.find(t => t.id === task);
  const role = data.roles[`${current.stage}:${agent}`];
  const planned = [...current.agents, ...current.extra].find(a => a.name === agent);
  const rows = event ? [event] : data.events.filter(r => focus ? r.task === task :
    r.stage === current.stage && (!agent || r.agent === agent));
  const models = unique(rows.flatMap(r => r.model ? [r.model] : []));
  const observed = (kind: string) => rows.flatMap(r => r.kind === kind && r.path ? [r.path] : []);
  const inputs = rows.flatMap(r => Object.values(r.manifest ?? {}).flat());
  const callTimes = rows.flatMap(r => r.elapsed_seconds != null ? [`${r.elapsed_seconds}s`] : []);
  const starts = new Map<string, string>();
  for (const r of rows) {
    if (r.kind === "agent_start" && r.run && r.at) starts.set(r.run, r.at);
    if (r.kind === "agent_stop" && r.run) {
      const elapsed = duration(starts.get(r.run), r.at);
      if (elapsed) callTimes.push(elapsed);
      starts.delete(r.run);
    }
  }
  const since = focus?.log.filter(l => l.action === "start").at(-1);
  const finish = focus?.log.filter(l => ["done", "fail"].includes(l.action)).at(-1);
  const elapsed = event || agent ? "" : focus ? duration(since?.ts, finish?.ts) : duration(st.started, st.ended);
  const label = event ? words(event.kind) : focus ? `${focus.id} · ${focus.title}` : agent ? agentTitle(agent) : current.title;
  const roleStatus = (a: { name: string; status: string }) => {
    const calls = data.events.filter(r => r.stage === current.stage && r.agent === a.name && r.kind === "loop_dispatch").length;
    return calls ? `${calls} loop dispatch${calls === 1 ? "" : "es"}${a.status === "working" ? " · working" : ""}` : a.status;
  };
  const description = event ? [stamp(event.at), event.stage, event.agent, event.task].filter(Boolean).join(" · ") :
    focus ? words(focus.status) : agent ? (planned ? `${roleStatus(planned)} · ${planned.runs} hook runs` : "Observed role") : words(st.status);
  const steps = unique(current.agents.filter(a => a.status !== "skipped").map(a => String(a.step))).sort((a,b) => Number(a)-Number(b));
  const stageOnly = !focus && !agent && !event;
  const inspector = useRef<HTMLElement>(null);
  function choose(next: { stage?: string; task?: string; agent?: string; event?: Observation }) {
    if (next.stage) setStage(next.stage);
    setAgent(next.agent ?? ""); setTask(next.task ?? ""); setEventIndex(next.event?.index);
    if (matchMedia("(max-width: 800px)").matches) inspector.current?.focus();
  }
  const agentNode = (a: { name: string; status: string }) =>
    <button key={a.name} className={`exec-node ${a.status}`} aria-pressed={a.name === agent && !event}
      onClick={() => choose({ agent: a.name })}><b>{agentTitle(a.name)}</b><small>{roleStatus(a)}</small></button>;
  return <>
    <div className="inspect-heading"><h2>Execution canvas</h2>
      <div className="inspect-switch">
        <button onClick={() => { showTime(false); setEventIndex(undefined); }} aria-pressed={!timeline}>Dependencies</button>
        <button onClick={() => showTime(true)} aria-pressed={timeline}>Timeline</button>
      </div>
    </div>
    <div className="inspect-body">
      <div className="exec-chart">
        {timeline ? <>
          <p>Recorded events, newest first. Times do not imply dependencies.</p>
          {!data.events.length && <p>No recorded events yet.</p>}
          {data.events.slice().reverse().map(e => <button key={e.index} className="exec-event"
            aria-pressed={event === e}
            onClick={() => choose({ event: e })}>
            <time>{stamp(e.at)}</time><b>{words(e.kind)}</b>
            <span>{[e.task, e.agent ? agentTitle(e.agent) : e.stage, e.path].filter(Boolean).join(" · ")}</span>
          </button>)}
        </> : <>
          <h3>Workflow</h3>
          <div className="exec-steps" aria-label="Planned stage order">
            {flow.map(s => <button key={s.stage} className={`exec-node ${s.status}`} aria-pressed={current.stage === s.stage && stageOnly}
              onClick={() => choose({ stage: s.stage })}><b>{s.title}</b><small>{words(s.status)}</small></button>)}
          </div>
          <h3>{current.title} roles</h3>
          {steps.length ? <><p>Planned order. Roles in one step can run in parallel.</p>
            <div className="exec-steps">{steps.map(step => <div key={step} className="exec-step">
              <small>Step {step}</small>
              {current.agents.filter(a => String(a.step) === step && a.status !== "skipped").map(agentNode)}
            </div>)}</div></> : <p>No active agent steps planned.</p>}
          {!!current.extra.length && <><h3>Outside the plan</h3><div className="exec-extras">{current.extra.map(agentNode)}</div></>}
          {current.agents.some(a => a.status === "skipped") && <div className="exec-extras">{current.agents.filter(a => a.status === "skipped").map(agentNode)}</div>}
          <h3>Task dependencies</h3>
          {!item.tasks.length ? <p>No tasks planned yet.</p> : <>
            <p>Arrows show declared dependencies.{item.coders && ` Coder limit: ${item.coders.effective}.`}
              {data.ready.length > 0 && ` Eligible by dependencies and capacity: ${data.ready.join(", ")}.`}</p>
            <div className="exec-dag"><TaskDag tasks={item.tasks} reviews={item.reviews} selected={task} select={id => choose({ task: id })} /></div>
          </>}
        </>}
      </div>
      <aside className="node-detail" tabIndex={-1} ref={inspector} aria-label="Selected node">
        <div aria-live="polite"><h3>{label}</h3><p>{description}</p></div>
        <dl>
          {focus && <><dt>Depends on</dt><dd>{focus.deps.join(", ") || "No dependencies"}</dd>
            <dt>Task scope</dt><dd><Paths paths={data.scope[task] ?? []} /></dd>
            <dt>Attempts</dt><dd>{focus.attempts}{item.loop?.reasons?.[task] && ` · Last failure: ${words(item.loop.reasons[task])}`}</dd>
            <dt>Findings</dt><dd>{item.reviews[task] ? (/^(APPROVE|REQUEST_CHANGES|REJECT)$/.test(item.reviews[task]) ? words(item.reviews[task]) : "Review recorded") : "No review recorded"}
              {item.defects?.filter(d => d.task === task).map(d => <code key={d.id}>{d.id} · {d.severity} · {d.status}</code>)}</dd></>}
          {stageOnly && <><dt>Human gate</dt><dd>{st.gate.join(", ") || "None configured"}{st.decision && ` · ${st.decision.result}`}</dd>
            <dt>Stage artifacts</dt><dd><Paths paths={data.artifacts[current.stage] ?? []} /></dd></>}
          {role && <><dt>Planned output</dt><dd>{role.output || "Not specified"}</dd></>}
          <dt>Model</dt><dd>{models.join(", ") || (role?.model ? `${role.model} (configured)` : "Not recorded")}</dd>
          <dt>Duration</dt><dd>{elapsed ? `${elapsed}${focus ? " latest attempt" : " stage"}` : !callTimes.length && "Not recorded"}
            {!!callTimes.length && <div>Individual calls: {callTimes.join(", ")}</div>}</dd>
          <dt>Usage</dt><dd><Meter rows={rows} /></dd>
          <dt>Dispatched inputs</dt><dd><Paths paths={inputs} /></dd>
          <dt>Observed reads</dt><dd><Paths paths={observed("read")} /></dd>
          <dt>Observed edits</dt><dd><Paths paths={observed("edit")} /></dd>
          {!!rows.filter(r => r.kind === "task_fail" || r.kind === "gate_rejected").length &&
            <><dt>Recorded issues</dt><dd>{rows.filter(r => r.kind === "task_fail" || r.kind === "gate_rejected").map((r,i) =>
              <code key={i}>{r.task} {words(r.kind)} · {stamp(r.at)}</code>)}</dd></>}
        </dl>
      </aside>
    </div>
  </>;
}

function Explorer({ item, data, reload }: Data & { reload: () => void }) {
  const [recorded, history] = useState(false);
  const [saving, save] = useState(false);
  const [notice, message] = useState("");
  const [error, fail] = useState("");
  const busy = item.run || item.agents_active || item.tasks.some(t => ["running", "in_review"].includes(t.status));
  const accepting = ["pending", "in_progress", "blocked"].includes(item.stages.development.status) && item.status !== "done";
  async function pin(ref?: ContextReference) {
    save(true); fail(""); message("");
    try {
      await factoryApi.pin(item.id, ref);
      message(ref ? "Pinned for the next autonomous development context." : "Appendix excluded from the loop.");
      reload();
    } catch (e) { fail((e as Error).message); }
    finally { save(false); }
  }
  const options = data.references.filter(r => r.id);
  const dispatch = data.events.filter(r => r.manifest).reverse();
  const reads = data.events.filter(r => r.kind === "read");
  const decisions = Object.entries(item.stages).filter(([,s]) => s.decision || s.feedback.length || s.status === "awaiting_approval");
  const failures = item.tasks.filter(t => t.log.some(l => l.action === "fail") || item.loop?.reasons?.[t.id]);
  const scopes = Object.entries(data.scope).filter(([, paths]) => paths.length);
  return <>
    <div className="inspect-heading"><h2>Context Explorer</h2>
      <div className="inspect-switch">
        <button onClick={() => history(false)} aria-pressed={!recorded}>Preview</button>
        <button onClick={() => history(true)} aria-pressed={recorded}>Recorded</button>
      </div>
    </div>
    <div className="inspect-body">
      <div className="context-list">
        {recorded ? <>
          <h3>Loop dispatches</h3>
          <p>Names assembled before each call, not proof that the provider processed them. No prompt contents.</p>
          {!dispatch.length && <p>No dispatch manifests recorded.</p>}
          {dispatch.map((r, i) => <details key={i} open={i === 0}>
            <summary>{[r.task, r.agent, r.attempt != null && `Attempt ${r.attempt}`, stamp(r.at)].filter(Boolean).join(" · ")}</summary>
            <p>Graph: {r.graph ? "included" : "not sent"} · Feedback: {r.feedback ? "included" : "not sent"} · Prior attempt: {r.previous ? "included" : "not sent"}</p>
            {Object.entries(r.manifest!).map(([name, paths]) => paths.length ? <div key={name}><b>{words(name)}</b><Paths paths={paths} /></div> : null)}
          </details>)}
          <h3>Observed reads</h3>
          {!reads.length && <p>No file reads recorded.</p>}
          {reads.map((r,i) => <div key={i} className="context-row"><code>{r.path}</code><small>{r.agent} · {stamp(r.at)}</small></div>)}
        </> : <>
          <p>Potential inputs for {item.current_stage ?? "this item"}{data.enabled && " and the development loop"}. A listed file is not proof of use.</p>
          {data.warning && <p role="alert">{data.warning}</p>}
          {data.enabled && <><h3>Optional loop appendix</h3>
            <p>Pin one approved reference for upcoming autonomous development calls. A new pin replaces the last. Required evidence stays in place.</p>
            {busy && <p>Wait for active work to stop before changing inputs.</p>}
            {!accepting && <p>Development is not accepting new pins.</p>}
            {data.stale && <p role="alert">Pinned file changed or unavailable. Review and pin again, or clear it before retrying.</p>}
            {!options.length && <p>No eligible design or planning appendices.</p>}
            {options.map(r => <div className="context-row" key={r.id}>
              <div><code>{r.path}</code><small>{r.state === "Pinned" ? "Pinned for loop" : "Excluded from loop"}{r.planned && " · also in stage plan"}</small></div>
              <button className="btn" disabled={!!busy || saving || (r.state !== "Pinned" && !accepting)}
                onClick={() => pin(r.state === "Pinned" ? undefined : r)}>{r.state === "Pinned" ? "Exclude" : "Pin"}</button>
            </div>)}
          </>}
          {data.stale && <button className="btn" disabled={saving || !!busy} onClick={() => pin()}>Clear stale pin</button>}
          {error && <p role="alert">{error} <button className="link" onClick={reload}>Refresh</button></p>}
          {notice && <p role="status">{notice}</p>}
          {["Specification", "Standards", "Workflow files"].map(source => {
            const files = data.references.filter(r => r.source === source && !r.id);
            return <div key={source}><h3>{source}</h3>
              {!files.length && <p>No references listed.</p>}
              {files.map(r => <div key={r.path} className="context-row">
                <div><code>{r.path}</code><small>{[r.required && "Loop required", r.planned && "Stage plan"].filter(Boolean).join(" · ") || "Configured reference"}</small></div>
                <span className={r.state === "Present" ? "available" : "missing"}>{r.state}</span>
              </div>)}
            </div>;
          })}
          <h3>Task file scope</h3>
          <p>{item.stages.planning.status === "approved" ? "Planning approved" : "Plan approval not recorded"}. Configured loop paths override task paths. The engine validates scope at execution.</p>
          {!scopes.length && <p>No task paths recorded.</p>}
          {scopes.map(([task, paths]) => <div className="context-row" key={task}><b>{task}</b><div><Paths paths={paths} /></div></div>)}
        </>}
      </div>
      <aside className="node-detail" aria-label="Context summary">
        <h3>Item evidence</h3><dl>
          <dt>Jira source</dt><dd>{item.jira ? `${item.jira.key} · imported snapshot` : "No Jira import"}</dd>
          <dt>Branch graph</dt><dd>{data.graph}</dd>
          <dt>Decisions</dt><dd>{!decisions.length && "None recorded"}
            {decisions.map(([stage, s]) => <div key={stage}>{item.stage_titles[stage] || stage} · {s.decision?.result ?? words(s.status)}
              {!!s.feedback.length && ` · ${s.feedback.length} feedback entries`}</div>)}</dd>
          <dt>Prior failures</dt><dd>{!failures.length && "None recorded"}
            {failures.map(t => <div key={t.id}>{t.id} · {item.loop?.reasons?.[t.id] ?? "failed attempt"}</div>)}</dd>
          <dt>Recorded usage</dt><dd><Meter rows={data.events.filter(r => r.kind !== "run_finished")} /></dd>
          <dt>Dashboard runs</dt><dd><Meter rows={data.events.filter(r => r.kind === "run_finished")} /></dd>
        </dl>
        <p>Costs can overlap. Estimates are not bills. Only recorded usage is shown.</p>
      </aside>
    </div>
  </>;
}

export function InspectRun({ item, version, canvas }: { item: ItemDetail; version: number; canvas: boolean }) {
  const [data, setData] = useState<ItemContext>();
  const [error, fail] = useState("");
  const [refresh, update] = useState(0);
  const reload = () => update(n => n + 1);
  useEffect(() => {
    let active = true;
    factoryApi.context(item.id).then(result => { if (active) { setData(result); fail(""); } },
      (e: Error) => { if (active) fail(e.message); });
    return () => { active = false; };
  }, [item.id, version, refresh]);
  if (error) return <p role="alert">{error} <button className="btn" onClick={reload}>Retry</button></p>;
  if (!data) return <p role="status">Loading work-item evidence…</p>;
  return <div className="run-inspect">
    {data.limited && <p>Showing observations from the latest 2,000 item events. Earlier usage may be missing.</p>}
    {canvas ? <Canvas {...{ item, data }} /> : <Explorer {...{ item, data, reload }} />}
  </div>;
}
