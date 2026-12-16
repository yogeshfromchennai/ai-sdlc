import { useEffect, useRef, useState, type ReactNode } from "react";
import { agentTitle, clock, since, stageTitle, type Item, type LiveAgent, type Project, type SdlcEvent } from "../api";
import { Logo } from "./Logo";
import { NotifyBell } from "./NotifyBell";
import { ThemeSwitch } from "./ThemeSwitch";
import { FactoryCopilot, type Follow } from "./FactoryCopilot";

const pages = {
  home: ["Home", "M3 10L12 3L21 10V21H15V14H9V21H3Z"],
  jira: ["Jira inbox", "M3 14L6 4H18L21 14V20H3ZM3 14H9L10 16H14L15 14H21"],
  board: ["Work items", "M3 4H21V20H3ZM9 4V20M15 4V20"],
  approvals: ["Approvals", "M4 4H20V20H4ZM8 12L11 15L17 9"],
  agents: ["Agents", "M5 7H19V19H5ZM12 3V7M9 12V14M15 12V14M2 11V15M22 11V15"],
  analytics: ["Analytics", "M4 20V12M10 20V4M16 20V9M22 20V15"],
  graph: ["Code graph", "M4 8V16M8 5H14Q19 5 19 10V16M7 19H16M1 2H7V8H1ZM1 16H7V22H1ZM16 16H22V22H16Z"],
  library: ["Library & skills", "M4 4V20M9 4V20M14 5L20 20"],
  connectors: ["Connectors", "M8 3V8M16 3V8M5 8H19V11A7 7 0 0 1 5 11ZM12 18V22"],
  settings: ["Settings", "M3 7H9M15 7H21M3 17H13M19 17H21M9 4H15V10H9ZM13 14H19V20H13Z"],
};
export type View = keyof typeof pages;
const pageIds = Object.keys(pages) as View[];
export const currentView = () => pageIds.find(v => location.hash === `#${v}`) ?? "home";
export const needsDecision = (i: Item) => i.current_stage && i.stages[i.current_stage]?.status === "awaiting_approval";

export function Workspace({ view, show, open, items, project, connected, user, signOut, children, selected, follow }: {
  follow: Follow;
  view: View; show: (v: View) => void; open: (id: string) => void; items: Item[]; project: Project | null;
  connected: boolean; user: string; signOut: () => void; children: ReactNode; selected: string | null;
}) {
  const [compact, collapse] = useState(localStorage.getItem("sdlc-compact") === "yes");
  const [mobile, menu] = useState(false);
  const [query, search] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const main = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (main.current) main.current.inert = mobile;
    if (mobile) document.querySelector<HTMLButtonElement>(".rail [aria-current]")?.focus();
    const desktop = matchMedia("(min-width: 881px)");
    const reset = () => menu(false);
    desktop.addEventListener("change", reset);
    return () => desktop.removeEventListener("change", reset);
  }, [mobile]);
  const gates = items.filter(needsDecision).length;
  const q = query.trim().toLowerCase();
  const results = items.filter(i => `${i.id} ${i.title} ${i.jira?.key ?? ""}`.toLowerCase().includes(q)).slice(0, 15);
  const shortcuts = pageIds.filter(v => pages[v][0].toLowerCase().includes(q));
  function launch() {
    search(""); menu(false); dialog.current?.showModal(); field.current?.focus();
  }
  useEffect(() => {
    function keyboard(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); launch(); }
      if (e.key === "Escape") menu(false);
    }
    window.addEventListener("keydown", keyboard);
    return () => window.removeEventListener("keydown", keyboard);
  }, []);
  function navigate(v: View) { menu(false); dialog.current?.close(); show(v); }
  function choose(id: string) { dialog.current?.close(); open(id); }
  return <div className={`workspace${compact ? " compact" : ""}${mobile ? " nav-open" : ""}`}>
    <a className="skip-main" href="#workspace-main" onClick={e => { e.preventDefault(); document.getElementById("workspace-main")?.focus(); }}>Skip navigation</a>
    {mobile && <button className="nav-cover" aria-label="Close navigation" onClick={() => menu(false)} />}
    <aside className="rail" id="workspace-nav">
      <div className="rail-brand" title="AI-SDLC by Yogeshwaran Magesh"><Logo size={23} /><strong>AI-SDLC</strong>
        <button aria-label={compact ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!compact} className="rail-toggle"
          onClick={() => { collapse(!compact); localStorage.setItem("sdlc-compact", compact ? "no" : "yes"); }}>{compact ? "»" : "«"}</button>
      </div>
      <nav aria-label="Workspace">
        {pageIds.map(v => <button key={v} title={pages[v][0]} aria-label={pages[v][0]} aria-current={v === view ? "page" : undefined}
          onClick={() => navigate(v)}><svg viewBox="0 0 24 24" aria-hidden="true"><path d={pages[v][1]} /></svg>
          <span>{pages[v][0]}</span>{v === "approvals" && gates > 0 && <small>{gates}</small>}</button>)}
      </nav>
      <div className="rail-foot">Maintained by<br /><b>Yogeshwaran Magesh</b></div>
    </aside>
    <div className="ws-main" ref={main}>
      <header className="ws-bar">
        <button className="nav-toggle" aria-label="Open navigation" aria-controls="workspace-nav" aria-expanded={mobile} onClick={() => menu(true)}>☰</button>
        <strong title={project ? [project.root, project.project.type, ...project.stack.languages, project.stack.framework].filter(Boolean).join(" · ") : ""}>{project?.project.name ?? "Project"}</strong>
        <span className="ws-crumb">/</span><span className="ws-crumb">{view === "board" && selected ? "Live run" : pages[view][0]}</span>
        <span className="spacer" />
        <FactoryCopilot items={items} selected={selected} follow={follow} />
        <button className="ws-search" onClick={launch} aria-label="Search work items and pages"><svg viewBox="0 0 24 24"><circle cx="10" cy="10" r="7"/><path d="M15 15L21 21"/></svg>
          <span>Search</span><kbd>Ctrl K</kbd></button>
        <span className="ws-online" title={connected ? "Events connected" : "Reconnecting to event stream"}>
          <i className={`live-dot${connected ? " on" : ""}`} /><span>{connected ? "Connected" : "Reconnecting"}</span></span>
        <NotifyBell /><ThemeSwitch />
        <button className="ws-account" aria-label={`Sign out ${user}`} title={`Signed in as ${user} · Sign out`} onClick={signOut}>{user.slice(0, 2).toUpperCase()}</button>
      </header>
      <main id="workspace-main" tabIndex={-1}>{children}</main>
    </div>
    <dialog ref={dialog} className="finder" aria-label="Search work items and pages"
      onClick={e => { if (e.target === dialog.current) dialog.current.close(); }}>
      <div><input ref={field} type="search" placeholder="Search by Jira key, REQ, title or page" aria-label="Search"
        value={query} onChange={e => search(e.target.value)} onKeyDown={e => {
          if (e.key === "Enter" && results.length) choose(results[0].id);
          else if (e.key === "Enter" && shortcuts.length) navigate(shortcuts[0]);
        }} />
        {!results.length && !shortcuts.length && <p className="empty">No matching work items or pages.</p>}
        {results.map(i => <button key={i.id} onClick={() => choose(i.id)}><code>{i.id}</code> {i.title}</button>)}
        {shortcuts.map(v => <button key={v} onClick={() => navigate(v)}>Go to {pages[v][0]} →</button>)}
        <button onClick={() => dialog.current?.close()}>Close · Esc</button></div>
    </dialog>
  </div>;
}

export function Overview({ items, project, events, live, show, open }: {
  items: Item[]; project: Project | null; events: SdlcEvent[]; live: LiveAgent[]; show: (v: View) => void; open: (id: string) => void;
}) {
  const active = items.filter(i => i.status !== "done").sort((a, b) => b.updated.localeCompare(a.updated));
  const gates = active.filter(needsDecision);
  const recent = events.filter(e => e.req && e.event !== "session_idle").slice(-7).reverse();
  return <div className="overview">
    <section className="ws-box"><div className="ws-heading"><h2>Active work <small>{active.length}</small></h2>
      <button className="link" onClick={() => show("board")}>All work →</button></div>
      {!active.length && <p className="empty">No active items. Review a Jira story or describe new work above.</p>}
      {active.slice(0, 9).map(i => {
        const count = live.filter(a => a.req === i.id).length;
        return <button className="work-row" key={i.id} onClick={() => open(i.id)}>
          <code>{i.id}</code><span><strong>{i.title}</strong><small>{i.current_stage && stageTitle(project, i, i.current_stage)} · {since(i.updated)} ago</small></span>
          <span className={`ws-badge ${needsDecision(i) ? "amber" : i.status === "blocked" ? "bad" : count ? "blue" : ""}`}>
            {needsDecision(i) ? "Review" : i.status === "blocked" ? "Blocked" : count ? `${count} working` : "Open"}</span>
        </button>;
      })}
    </section>
    <div><section className="ws-box"><div className="ws-heading"><h2>Human gates <small>{gates.length}</small></h2>
      <button className="link" onClick={() => show("approvals")}>Inbox →</button></div>
      {!gates.length && <p className="muted">No gates awaiting approval.</p>}
      {gates.slice(0, 4).map(i => <button key={i.id} className="ws-line" onClick={() => show("approvals")}><code>{i.id}</code>{i.title}</button>)}</section>
      <section className="ws-box"><h2>Recent activity</h2>
        {!recent.length && <p className="muted">No events recorded.</p>}
        {recent.map((e, i) => <button className="ws-line" key={i} onClick={() => open(e.req!)}>
          <small>{clock(e.ts)}</small><span><code>{e.req}</code> {e.agent && agentTitle(e.agent)} {e.event.replaceAll("_", " ")}</span></button>)}</section>
    </div>
  </div>;
}
