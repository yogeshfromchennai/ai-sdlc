import { useEffect, useMemo, useState } from "react";
import { agentTitle, codersApi, settingsApi, type DocFormat, type ModelSettings, type Settings as Data } from "../api";
import { AgentAvatar } from "./Avatar";
import { Connectors } from "./Connectors";

const TIERS = ["haiku", "sonnet", "opus"];

const PROFILE_TEXT: Record<string, string> = {
  economy: "Opus only for the architect; Sonnet for most agents; Haiku for summaries, scripted checks and per-task code review.",
  quality: "Opus also for the security and PR reviewers; Sonnet for per-task code review. Costs more per work item.",
};

const FORMAT_TEXT: Record<DocFormat, { title: string; text: string }> = {
  short: {
    title: "Short",
    text: "A short spec and change template, and a word limit for every document. Every later agent re-reads these documents, so shorter ones cost less at every stage.",
  },
  long: {
    title: "Long",
    text: "The full templates with every section, and no word limits. For regulated work or when reviewers want everything written out.",
  },
};

const sourceText = (s: string) =>
  s.startsWith("models.agents") ? "set for this agent"
    : s.startsWith("models.stages") ? "from its stage"
      : s.startsWith("models.default") ? "from “all agents”"
        : `built-in (${s.replace(/^built-in,?\s*/, "") || "profile"})`;

/** Document format and the model each agent runs on, saved to sdlc.config.yaml. */
export function Settings({ openFile, openLibrary }: { openFile: (path: string) => void; openLibrary: () => void }) {
  const [data, setData] = useState<Data | null>(null);
  const [format, setFormat] = useState<DocFormat>("short");
  const [models, setModels] = useState<ModelSettings | null>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [docsFor, setDocsFor] = useState<DocFormat | null>(null);

  const take = (d: Data) => {
    setData(d);
    setFormat(d.documents.format);
    setModels(structuredClone(d.models));
  };
  useEffect(() => { settingsApi.get().then(take, (e: Error) => setErr(e.message)); }, []);

  const dirty = !!data && !!models && (format !== data.documents.format || JSON.stringify(models) !== JSON.stringify(data.models));

  // What each agent will run on with the unsaved choices: agent › stage › all agents › the profile's built-in.
  const effective = useMemo(() => {
    if (!data || !models) return [];
    const profile = models.profile || data.profile.default;
    const cap = (m: string) =>
      data.max_model && TIERS.includes(m) && TIERS.indexOf(m) > TIERS.indexOf(data.max_model) ? data.max_model : m;
    return data.agents.map((a) => {
      const [m, source] = models.agents[a.agent] ? [models.agents[a.agent], "models.agents"]
        : models.stages[a.stage] ? [models.stages[a.stage], "models.stages"]
          : models.default ? [models.default, "models.default"]
            : [a.profiles[profile] ?? a.builtin, `built-in, ${profile}`];
      return { ...a, model: cap(m), source: cap(m) === m ? source : `${source}, capped` };
    });
  }, [data, models]);

  if (err && !data) return <div className="error">{err}</div>;
  if (!data || !models) return <div className="empty">Loading…</div>;

  const set = (patch: Partial<ModelSettings>) => setModels({ ...models, ...patch });
  const setIn = (key: "stages" | "agents", name: string, value: string) => {
    const next = { ...models[key] };
    if (value) next[name] = value;
    else delete next[name];
    set({ [key]: next });
  };
  const price = (m: string) => data.prices[m] ? ` · $${data.prices[m].input}/$${data.prices[m].output}` : "";
  const counts = TIERS.map((t) => [t, effective.filter((a) => a.model === t).length] as const).filter(([, n]) => n);

  const choice = ({ value, onChange, unset, label }: { value: string; onChange: (v: string) => void; unset: string; label: string }) => (
    <select className="set-select" value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
      <option value="">{unset}</option>
      {[...data.choices, ...(value && !data.choices.includes(value) ? [value] : [])].map((m) => (
        <option key={m} value={m}>{m}{price(m)}</option>
      ))}
    </select>
  );

  const save = () => {
    setBusy(true);
    setErr("");
    settingsApi.save({ documents_format: format, models })
      .then((d) => { take(d); setMsg("Saved to sdlc.config.yaml. Agents started from now on use these settings."); },
        (e: Error) => setErr(e.message))
      .finally(() => setBusy(false));
  };

  const profile = models.profile || data.profile.default;
  return (
    <div className="library settings">
      <div className="lib-head">
        <div>
          <h1>Settings</h1>
          <p className="muted">
            How agents write documents and which Claude model each one runs on. Saved to <code>sdlc.config.yaml</code> and
            used straight away, no restart: the next agent started gets its new model, even within a run in progress.
            A run's orchestrator keeps the model it started with.
          </p>
        </div>
        <div className="lib-stats">
          {counts.map(([t, n]) => <div key={t}><b>{n}</b><span>on {t}</span></div>)}
        </div>
      </div>

      <Connectors />

      <section>
        <h2 className="lib-h2">Development <span className="muted small">stages.development.parallel_coders</span></h2>
        <div className="git-line coders-line">
          <label htmlFor="coders-default">Parallel coders by default</label>
          <select id="coders-default" className="coders-select" value={data.development.parallel_coders}
            onChange={(e) => codersApi.setDefault(Number(e.target.value)).then(take, (er: Error) => setErr(er.message))}>
            {Array.from({ length: data.development.max }, (_, i) => i + 1).map((n) => (
              <option key={n} value={n}>{n} {n === 1 ? "coder (one task at a time)" : "coders at once"}</option>
            ))}
          </select>
          <span className="muted small">How many tasks of one work item are coded at the same time. Each work item can
            override it when you start it or on its page.</span>
        </div>
      </section>

      <section>
        <h2 className="lib-h2">Documents <span className="muted small">documents.format</span></h2>
        <div className="set-options">
          {data.documents.formats.map((f) => (
            <label key={f} className={`set-option ${format === f ? "on" : ""}`}>
              <input type="radio" name="format" checked={format === f} onChange={() => setFormat(f)} />
              <span><b>{FORMAT_TEXT[f].title}</b>{f === "short" && <span className="muted small"> · default</span>}
                <span className="muted small set-option-text">{FORMAT_TEXT[f].text}</span>
                <button className="link small set-docs-link" aria-expanded={docsFor === f}
                  onClick={(e) => { e.preventDefault(); e.stopPropagation(); setDocsFor(docsFor === f ? null : f); }}>
                  {docsFor === f ? "Hide documents" : `View the ${data.documents.list.length} documents ›`}
                </button></span>
            </label>
          ))}
        </div>
        {docsFor && (
          <div className="panel lib-table set-docs">
            <div className="lib-group set-docs-head">
              <span>{FORMAT_TEXT[docsFor].title} documents: what agents write for each work item, and the template each starts from</span>
              <span className="spacer" />
              <button className="link small" onClick={() => setDocsFor(null)}>Close</button>
            </div>
            {data.documents.list.map((d) => {
              const v = d[docsFor];
              return (
                <div key={d.name} className="set-doc-row" role="button" tabIndex={0} title={`Open ${v.template}`}
                  onClick={() => openFile(v.template)} onKeyDown={(e) => e.key === "Enter" && openFile(v.template)}>
                  <span className="muted small">{d.group}</span>
                  <span className="lib-row-name"><b>{d.title}</b>
                    <span className="mono small">{v.template}{v.own_template && <span className="lib-use on">{docsFor} version</span>}</span></span>
                  <span className="small">{v.words ? `under ${v.words.toLocaleString()} words` : "no word limit"}</span>
                  <span className="lib-agents" title={d.agents.map(agentTitle).join(", ")}>
                    {d.agents.slice(0, 3).map((n) => <AgentAvatar key={n} name={n} size={20} />)}
                  </span>
                </div>
              );
            })}
            <div className="set-doc-foot muted small">
              {docsFor === "short"
                ? "Only the feature and change specs have their own short template; the other documents use the same template in both formats, with the word limit added under the title. "
                : "The full templates, every section filled in, no word limits. "}
              Click a document to read its template; to change one, use the <button className="link small" onClick={openLibrary}>Library</button>.
            </div>
          </div>
        )}
        <div className="muted small lib-hint">
          New work items start from the {format} spec template (see Library → Specs). One item can differ:{" "}
          <code>sdlc new "&lt;title&gt;" --format {format === "short" ? "long" : "short"}</code>. Items in progress use the new format for
          documents they have not created yet (design, plan, QA, release); documents already written are not changed.
        </div>
      </section>

      <section>
        <h2 className="lib-h2">Models <span className="muted small">models · price per million input/output tokens</span></h2>
        <div className="set-options">
          {data.profile.choices.map((p) => (
            <label key={p} className={`set-option ${profile === p ? "on" : ""}`}>
              <input type="radio" name="profile" checked={profile === p}
                onChange={() => set({ profile: p === data.profile.default ? "" : p })} />
              <span><b>{p.charAt(0).toUpperCase() + p.slice(1)}</b>{p === data.profile.default && <span className="muted small"> · default</span>}
                <span className="muted small set-option-text">{PROFILE_TEXT[p] ?? ""}</span></span>
            </label>
          ))}
        </div>

        <div className="panel lib-table">
          <div className="set-row">
            <span className="lib-row-name"><b>Orchestrator</b><span className="muted small">the /sdlc-run session that directs the agents</span></span>
            {choice({ label: "Orchestrator model", value: models.orchestrator, onChange: (v) => set({ orchestrator: v }),
              unset: `Built-in (${data.orchestrator.builtin})` })}
            <span />
          </div>
          <div className="set-row">
            <span className="lib-row-name"><b>All agents</b><span className="muted small">every agent not set by its stage or below</span></span>
            {choice({ label: "Model for all agents", value: models.default, onChange: (v) => set({ default: v }),
              unset: `Built-in per agent (${profile})` })}
            <span />
          </div>
        </div>
        {data.max_model && (
          <div className="set-note">Company policy caps every agent at <b>{data.max_model}</b>: a higher choice runs on {data.max_model}.</div>
        )}

        {data.stages.map((st) => (
          <div key={st.name} className="panel lib-table">
            <div className="set-row set-stage">
              <span className="lib-row-name"><b>{st.title}</b><span className="muted small">every agent in this stage</span></span>
              {choice({ label: `${st.title} model`, value: models.stages[st.name] ?? "", onChange: (v) => setIn("stages", st.name, v),
                unset: models.default ? `From all agents (${models.default})` : "Built-in per agent" })}
              <span />
            </div>
            {effective.filter((a) => a.stage === st.name).map((a) => (
              <div key={a.agent} className="set-row">
                <span className="set-agent"><AgentAvatar name={a.agent} size={22} />
                  <span className="lib-row-name"><span>{agentTitle(a.agent)}</span><span className="mono muted small">{a.agent}</span></span></span>
                {choice({ label: `${a.agent} model`, value: models.agents[a.agent] ?? "", onChange: (v) => setIn("agents", a.agent, v),
                  unset: models.stages[st.name] ? `From stage (${models.stages[st.name]})` : models.default ? `From all agents (${models.default})`
                    : `Built-in (${a.profiles[profile] ?? a.builtin})` })}
                <span className="set-effective"><span className={`set-model ${a.model}`}>{a.model}</span>
                  <span className="muted small">{sourceText(a.source)}</span></span>
              </div>
            ))}
          </div>
        ))}
        <div className="muted small lib-hint">
          The most specific choice wins: agent › stage › all agents › the profile's built-in model. In a terminal,{" "}
          <code>sdlc models</code> lists the same.
        </div>
      </section>

      <div className={`set-bar ${dirty ? "dirty" : ""}`}>
        {err ? <span className="error">{err}</span> : <span className="muted small">{dirty ? "Unsaved changes" : msg}</span>}
        <span className="spacer" />
        <button className="btn" disabled={busy || (!models.orchestrator && !models.default && !models.profile
          && !Object.keys(models.stages).length && !Object.keys(models.agents).length)}
          onClick={() => setModels({ profile: "", orchestrator: "", default: "", stages: {}, agents: {} })}
          title="Clear every model choice: back to the built-in economy models">Reset models</button>
        <button className="btn" disabled={busy || !dirty} onClick={() => take(data)}>Discard</button>
        <button className="btn primary" disabled={busy || !dirty} onClick={save}>{busy ? "Saving…" : "Save"}</button>
      </div>
    </div>
  );
}
