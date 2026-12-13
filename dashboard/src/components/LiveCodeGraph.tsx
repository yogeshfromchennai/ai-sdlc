import { useEffect, useMemo, useRef, useState } from "react";
import type { SdlcEvent } from "../api";
import { H, layout, type P, W } from "./GraphPicture";

const FILE_TOOLS = new Set(["Edit", "Write", "MultiEdit", "NotebookEdit"]);
const HOT_MS = 120_000; // a file edited in the last two minutes glows
const ROLE_COLOR: Record<string, string> = {
  coder: "#4e79a7", "test-writer": "#f28e2b", "code-reviewer": "#b07aa1", "integration-verifier": "#59a14f",
  "doc-writer": "#76b7b2", orchestrator: "#9c755f",
};
const role = (a?: string) => (a || "orchestrator").split(":").pop()!.replace(/^(dev|req|design|plan|qa|rel)-/, "");
const roleColor = (r: string) => ROLE_COLOR[r] || "#e15759";

/** A path as the project sees it: forward slashes, without an agent's private copy prefix or the repo folder. */
export function projectPath(p: string): string {
  let s = (p || "").replace(/\\/g, "/");
  const wt = s.match(/\.claude\/worktrees\/[^/]+\/(.*)$/);
  if (wt) s = wt[1];
  else if (/^([A-Za-z]:)?\//.test(s)) s = s.split("/").slice(-3).join("/"); // outside the repo: keep the tail
  return s.replace(/^\.\//, "");
}

type N = { id: string; kind: "module" | "file" | "task"; label: string; path?: string; edits: number; last: number; roles: Set<string> };
type L = { source: string; target: string };

/** Live: the code the agents are changing, as a graph that grows while they work. */
export function LiveCodeGraph({ events }: { events: SdlcEvent[] }) {
  const [paperwork, setPaperwork] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now());
  const seed = useRef<Map<string, P>>(new Map());
  // zoom and pan: k = scale, x/y = offset in picture units
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ x: number; y: number; vx: number; vy: number; moved: boolean } | null>(null);
  const zoomAt = (factor: number, mx = W / 2, my = H / 2) =>
    setView((v) => {
      const k = Math.min(6, Math.max(0.25, v.k * factor));
      return { k, x: mx - ((mx - v.x) * k) / v.k, y: my - ((my - v.y) * k) / v.k };
    });
  // wheel zoom needs a non-passive listener, otherwise the page scrolls too
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      zoomAt(e.deltaY < 0 ? 1.15 : 1 / 1.15, ((e.clientX - r.left) / r.width) * W, ((e.clientY - r.top) / r.height) * H);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  });
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 5000); return () => clearInterval(t); }, []);

  const { nodes, links, touches } = useMemo(() => {
    const nodes = new Map<string, N>(), links = new Map<string, L>(), touches: Record<string, SdlcEvent[]> = {};
    const node = (id: string, kind: N["kind"], label: string, path?: string) =>
      nodes.get(id) ?? (nodes.set(id, { id, kind, label, path, edits: 0, last: 0, roles: new Set() }), nodes.get(id)!);
    for (const e of events) {
      if (e.event !== "tool_use" || !FILE_TOOLS.has(e.tool || "") || !e.detail) continue;
      const path = projectPath(e.detail);
      if (!paperwork && /^(\.sdlc|\.claude)\//.test(path)) continue;
      const parts = path.split("/");
      const mod = parts.length > 1 ? parts[0] : "(project root)";
      const t = new Date(e.ts).getTime(), r = role(e.agent);
      const m = node(`m:${mod}`, "module", mod), f = node(`f:${path}`, "file", parts[parts.length - 1], path);
      const task = node(`t:${e.task || r}`, "task", e.task ? e.task : r);
      for (const n of [m, f, task]) { n.edits++; n.last = Math.max(n.last, t); n.roles.add(r); }
      links.set(`${m.id}>${f.id}`, { source: m.id, target: f.id });
      links.set(`${task.id}>${f.id}`, { source: task.id, target: f.id });
      (touches[f.id] ||= []).push(e);
      (touches[task.id] ||= []).push(e);
    }
    return { nodes: [...nodes.values()], links: [...links.values()], touches };
  }, [events, paperwork]);

  const pos = useMemo(() => {
    const p = layout(nodes, links, seed.current, seed.current.size ? 120 : 320);
    seed.current = p;
    return p;
  }, [nodes, links]);

  const near = useMemo(() => {
    if (!sel) return null;
    const s = new Set([sel]);
    links.forEach((l) => { if (l.source === sel) s.add(l.target); if (l.target === sel) s.add(l.source); });
    return s;
  }, [sel, links]);

  const files = nodes.filter((n) => n.kind === "file");
  const hot = files.filter((n) => now - n.last < HOT_MS).length;
  const selNode = nodes.find((n) => n.id === sel);
  const radius = (n: N) => n.kind === "module" ? 16 + Math.min(14, n.edits / 3) : n.kind === "task" ? 9 : 5 + Math.min(8, n.edits);

  return (
    <div className="lcg">
      <div className="lcg-bar small">
        <span><b>{files.length}</b> files in <b>{nodes.filter((n) => n.kind === "module").length}</b> modules,
          changed by <b>{nodes.filter((n) => n.kind === "task").length}</b> tasks{hot ? <> · <span className="lcg-hot-text">{hot} changing now</span></> : ""}</span>
        <label><input type="checkbox" checked={paperwork} onChange={(e) => setPaperwork(e.target.checked)} /> Include SDLC paperwork (.sdlc)</label>
      </div>
      {nodes.length === 0 ? (
        <p className="muted small">No code changed yet{paperwork ? "" : " (SDLC paperwork hidden)"}. As agents edit files, their modules, files and tasks appear here and grow.</p>
      ) : (
        <div className="graph-pic-body">
          <div className="lcg-canvas">
          <div className="lcg-zoom">
            <button className="btn" title="Zoom in" onClick={() => zoomAt(1.3)}>+</button>
            <span className="small muted" title="Zoom level">{Math.round(view.k * 100)}%</span>
            <button className="btn" title="Zoom out" onClick={() => zoomAt(1 / 1.3)}>−</button>
            <button className="btn small" title="Show the whole graph" onClick={() => setView({ x: 0, y: 0, k: 1 })}>Fit</button>
          </div>
          <svg ref={svg} viewBox={`0 0 ${W} ${H}`} className={`graph-svg lcg-svg ${drag.current ? "dragging" : ""}`}
            onMouseDown={(e) => { drag.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false }; }}
            onMouseMove={(e) => {
              const d = drag.current;
              if (!d) return;
              if (Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) > 3) d.moved = true;
              const s = W / svg.current!.getBoundingClientRect().width;
              setView((v) => ({ ...v, x: d.vx + (e.clientX - d.x) * s, y: d.vy + (e.clientY - d.y) * s }));
            }}
            onMouseUp={() => { setTimeout(() => { drag.current = null; }); }} onMouseLeave={() => { drag.current = null; }}
            onClick={(e) => { if (e.target === e.currentTarget && !drag.current?.moved) setSel(null); }}>
            <g transform={`translate(${view.x},${view.y}) scale(${view.k})`}>
            {links.map((l, i) => {
              const a = pos.get(l.source), b = pos.get(l.target);
              if (!a || !b) return null;
              const on = !near || (near.has(l.source) && near.has(l.target));
              return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} className={`graph-edge ${l.source.startsWith("t:") ? "lcg-task-edge" : ""} ${on ? "" : "faded"}`} />;
            })}
            {nodes.map((n) => {
              const p = pos.get(n.id)!;
              const isHot = now - n.last < HOT_MS && n.kind !== "module";
              const r = radius(n);
              const fill = n.kind === "module" ? "#59a14f" : n.kind === "task" ? roleColor([...n.roles][0]) : "#a0cbe8";
              return (
                <g key={n.id} transform={`translate(${p.x},${p.y})`} className={`graph-node lcg-${n.kind} ${near && !near.has(n.id) ? "faded" : ""} ${sel === n.id ? "sel" : ""}`}
                  onClick={(e) => { e.stopPropagation(); if (!drag.current?.moved) setSel(sel === n.id ? null : n.id); }}>
                  {isHot && <circle r={r + 6} className="lcg-pulse" />}
                  {n.kind === "task" ? <rect x={-r} y={-r} width={r * 2} height={r * 2} rx={3} fill={fill} /> : <circle r={r} fill={fill} />}
                  {(n.kind !== "file" || isHot || sel === n.id || (near?.has(n.id) ?? false)) &&
                    <text y={n.kind === "module" ? 4 : r + 11} textAnchor="middle" className={n.kind === "module" ? "lcg-mod-label" : ""}>{n.label}</text>}
                  <title>{n.path || n.label}{` · ${n.edits} change${n.edits === 1 ? "" : "s"}`}</title>
                </g>
              );
            })}
            </g>
          </svg>
          </div>
          <aside className="graph-side">
            {selNode ? (
              <>
                <div className="muted small">{selNode.kind === "module" ? "Module" : selNode.kind === "task" ? "Task" : "File"}</div>
                <h4 style={{ wordBreak: "break-all" }}>{selNode.path || selNode.label}</h4>
                <div className="small">{selNode.edits} change{selNode.edits === 1 ? "" : "s"}, last at {new Date(selNode.last).toLocaleTimeString()}</div>
                {selNode.kind !== "module" && (
                  <ul className="graph-facts">
                    {(touches[selNode.id] || []).slice(-25).reverse().map((e, i) => (
                      <li key={i}><span className="small">{new Date(e.ts).toLocaleTimeString()} · {role(e.agent)}{e.task ? ` · ${e.task}` : ""}</span>
                        {selNode.kind === "task" && <code className="small">{projectPath(e.detail || "")}</code>}</li>))}
                  </ul>
                )}
                {selNode.kind === "module" && (
                  <ul className="graph-facts">
                    {links.filter((l) => l.source === selNode.id).map((l) => nodes.find((n) => n.id === l.target)!).sort((a, b) => b.last - a.last).map((f) => (
                      <li key={f.id}><a href="#" onClick={(e) => { e.preventDefault(); setSel(f.id); }}><code className="small">{f.path}</code></a></li>))}
                  </ul>
                )}
              </>
            ) : (
              <div className="muted small lcg-legend">
                <p>The code being changed in this work item, growing as agents work.</p>
                <p><span className="dot" style={{ background: "#59a14f" }} /> module · <span className="dot" style={{ background: "#a0cbe8" }} /> file ·{" "}
                  <span className="sq" style={{ background: ROLE_COLOR.coder }} /> task (colour = agent)</p>
                <p><span className="lcg-pulse-dot" /> glowing: changed in the last two minutes. Bigger: changed more often.</p>
                <p>Click anything to see who changed what, and when. Use + / − or the mouse wheel to zoom, drag to move, Fit to see it all.</p>
              </div>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
