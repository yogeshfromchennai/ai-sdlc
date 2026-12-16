import { useEffect, useState } from "react";
import { api, type SdlcEvent } from "../api";
import { LiveCodeGraph, projectPath } from "./LiveCodeGraph";

const FILE_TOOLS = new Set(["Edit", "Write", "MultiEdit", "NotebookEdit"]);
const verb: Record<string, string> = { Edit: "edited", MultiEdit: "edited", Write: "wrote", NotebookEdit: "edited" };
const time = (ts: string) => new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const who = (a?: string) => (a || "orchestrator").split(":").pop()!.replace(/^(dev|req|design|plan|qa|rel)-/, "");

/** Under the stage hub: what the agents are changing right now, newest first, updated as events stream in. */
export function LiveChanges({ req, version, events }: { req: string; version: number; events?: SdlcEvent[] }) {
  const [evs, setEvs] = useState<SdlcEvent[]>([]);
  const [all, setAll] = useState(false);
  const [mode, setMode] = useState<"graph" | "list">("graph");
  useEffect(() => {
    if (events) { setEvs(events.filter(x => x.event === "tool_use")); return; }
    api.events(2000, req).then((e) => setEvs(e.filter((x) => x.event === "tool_use")), () => {});
  }, [req, version, events]);
  const shown = evs.filter((e) => all || FILE_TOOLS.has(e.tool || "")).slice(-60).reverse();
  const files = new Set(evs.filter((e) => FILE_TOOLS.has(e.tool || "")).map((e) => projectPath(e.detail || ""))).size;
  return (
    <section className="live-changes">
      <div className="live-changes-head">
        <h3>Live changes <span className="muted small">· {files} file{files === 1 ? "" : "s"} touched</span></h3>
        <div className="seg small">
          <button className={mode === "graph" ? "on" : ""} onClick={() => setMode("graph")}>Graph</button>
          <button className={mode === "list" ? "on" : ""} onClick={() => setMode("list")}>List</button>
        </div>
        {mode === "list" && <label className="small"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Also show commands</label>}
      </div>
      {mode === "graph" ? <LiveCodeGraph events={evs} /> : shown.length === 0 ? <p className="muted small">No changes yet. When agents edit files they appear here as it happens.</p> : (
        <ul>
          {shown.map((e, i) => {
            const file = FILE_TOOLS.has(e.tool || "");
            return (
              <li key={`${e.ts}-${i}`} className={file ? "file" : "cmd"}>
                <span className="muted small lc-time">{time(e.ts)}</span>
                <span className="chip lc-agent">{who(e.agent)}{e.task ? ` · ${e.task}` : ""}</span>
                <span className="lc-verb small">{file ? verb[e.tool!] || "changed" : "ran"}</span>
                <code className="lc-what" title={e.detail}>{file ? projectPath(e.detail || "") : e.detail}</code>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
