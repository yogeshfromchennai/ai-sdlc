import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Item, type LiveAgent, type Metrics, type Project, type RunSection, type SdlcEvent } from "./api";
import { Activity } from "./components/Activity";
import { FileViewer } from "./components/FileViewer";
import { Home } from "./components/Home";
import { Library } from "./components/Library";
import { CodeGraphView } from "./components/CodeGraph";
import { Inbox } from "./components/Inbox";
import { ItemDetail } from "./components/ItemDetail";
import { Kpis } from "./components/Kpis";
import { LiveAgents } from "./components/LiveAgents";
import { UsagePanel } from "./components/UsagePanel";
import { Pipeline } from "./components/Pipeline";
import { Settings } from "./components/Settings";
import { currentView, Overview, Workspace, type View } from "./components/Workspace";
import { JiraInbox } from "./components/JiraInbox";
import { Connectors } from "./components/Connectors";
import { AgentCenter, Analytics } from "./components/Operations";
import * as notify from "./notify";

const hashId = () => (location.hash.match(/REQ-\d+/) ?? [null])[0];
const hashSection = () => (["canvas", "context", "impact", "evidence"] as const).find(v => location.hash.endsWith(`/${v}`)) ?? "activity";

export default function App({ user, onSignOut }: { user: string; onSignOut: () => void }) {
  const [project, setProject] = useState<Project | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [events, setEvents] = useState<SdlcEvent[]>([]);
  const [live, setLive] = useState<LiveAgent[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [selected, setSelected] = useState<string | null>(hashId());
  const [section, setSection] = useState<RunSection>(hashSection);
  const [jump, setJump] = useState(0);
  const [file, setFile] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [connected, setConnected] = useState(false);
  const [version, setVersion] = useState(0);
  const [now, setNow] = useState(Date.now());
  const [error, setError] = useState("");
  const [view, setView] = useState<View>(hashId() ? "board" : currentView());
  const [reference, setReference] = useState("");
  const [message, setMessage] = useState("");
  const timer = useRef<number>();

  const refresh = useCallback(() => {
    Promise.all([api.items(), api.live(), api.metrics()])
      .then(([i, l, m]) => {
        setItems(i);
        setLive(l);
        setMetrics(m);
        setVersion((v) => v + 1);
        setError("");
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  // Coalesce bursts of events (an agent editing many files) into one refresh.
  const soon = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(refresh, 300);
  }, [refresh]);

  useEffect(() => {
    api.project().then(setProject, (e: Error) => setError(e.message));
    api.events(500).then(setEvents, (e: Error) => setMessage(e.message));
    refresh();
    const es = new EventSource("/api/stream");
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    es.onmessage = (m) => {
      const ev = JSON.parse(m.data) as SdlcEvent;
      if (!ev.event) return;
      setEvents((prev) => [...prev.slice(-999), ev]);
      notify.fromEvent(ev);
      soon();
    };
    const poll = window.setInterval(refresh, 15000);
    const tick = window.setInterval(() => setNow(Date.now()), 1000);
    return () => {
      es.close();
      window.clearTimeout(timer.current);
      window.clearInterval(poll);
      window.clearInterval(tick);
    };
  }, [refresh, soon]);

  useEffect(() => {
    const route = () => {
      if (location.hash === "#workspace-main") return;
      setSelected(hashId()); setView(hashId() ? "board" : currentView());
      setSection(hashSection());
      setReference(""); setMessage(""); setFile(null);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", route);
    return () => window.removeEventListener("hashchange", route);
  }, []);

  const show = (v: View) => {
    setSelected(null);
    setReference("");
    setMessage("");
    setView(v);
    if (location.hash !== `#${v}`) history.pushState(null, "", `#${v}`);
    window.scrollTo(0, 0);
  };

  const openItem = (id: string, notice = "", target: RunSection = "activity") => {
    setMessage(notice);
    setView("board");
    setSelected(id);
    setSection(target);
    const hash = `#${id}${target === "activity" ? "" : `/${target}`}`;
    if (location.hash !== hash) history.pushState(null, "", hash);
    refresh();
    window.scrollTo(0, 0);
  };
  notify.onOpen(openItem); // clicking a desktop notification opens its work item

  return (
    <Workspace {...{ view, show, items, project, connected, selected, user }} signOut={onSignOut} open={openItem}
      follow={(id, target) => {
        if (target === "approvals") show("approvals");
        else { setJump(n => n + 1); openItem(id, "", target); }
      }}>
      {error && <p className="ws-note bad" role="alert">{error}</p>}
      {message && <p className="ws-note" role="status">{message} <button className="link" onClick={() => setMessage("")}>Dismiss</button></p>}
      {view === "graph" && <CodeGraphView />}
      {view === "connectors" && <><h1>Integration settings</h1><Connectors /></>}
      {view === "settings" && <Settings openFile={setFile} openLibrary={() => show("library")} />}
      {view === "library" && <Library openFile={setFile} openSettings={() => show("settings")} />}
      {view === "home" && <Home openItem={openItem} refresh={refresh} jira={ref => { show("jira"); setReference(ref); }}>
        <Overview {...{ items, project, events, live, show }} open={openItem} />
      </Home>}
      {view === "jira" && <JiraInbox key={reference} reference={reference} items={items} open={openItem} settings={() => show("connectors")} manual={() => show("home")} />}
      {view === "approvals" && <><h1>Approval inbox</h1><Inbox items={items} project={project} refresh={refresh} select={openItem} openFile={setFile} /></>}
      {view === "agents" && <AgentCenter {...{ live, events, now }} open={openItem} settings={() => show("settings")} />}
      {view === "analytics" && <Analytics {...{ items, metrics, live, version, events }} open={openItem} />}
      {view === "board" && selected && <ItemDetail key={`${selected}/${section}/${jump}`} id={selected} section={section} project={project} version={version} openFile={setFile} select={openItem} refresh={refresh}
        close={() => show("board")} approvals={() => show("approvals")} />}
      {view === "board" && !selected && <>
      <h1>Work items</h1>
      <Kpis items={items} metrics={metrics} live={live} />

      <div className="grid">
        <div className="col">
          <Pipeline items={items} project={project} metrics={metrics} selected={selected} select={id => id && openItem(id)} />
        </div>
        <div className="col">
          <LiveAgents live={live} now={now} select={openItem} />
          <UsagePanel id={selected} version={version} />
          <Activity events={events} reqs={items.map((i) => i.id)} filter={filter} setFilter={setFilter} />
        </div>
      </div>
      </>}

      {file && <FileViewer path={file} onClose={() => setFile(null)} />}
    </Workspace>
  );
}
