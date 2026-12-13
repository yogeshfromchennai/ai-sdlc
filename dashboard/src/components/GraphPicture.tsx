import { useEffect, useMemo, useRef, useState } from "react";
import { graphApi, type GraphData, type GraphNode } from "../api";

// One colour per kind of thing; readable on the light and the dark theme.
const PALETTE = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2", "#edc948", "#b07aa1", "#ff9da7",
  "#9c755f", "#86bcb6", "#d37295", "#8cd17d", "#a0cbe8", "#bab0ac"];
export const W = 1000, H = 640;

export type P = { x: number; y: number; vx: number; vy: number };

/** Lay the graph out once: a small force simulation (links pull, things push apart, a weak pull to the centre). */
export function layout(nodes: { id: string }[], links: { source: string; target: string }[],
  seed?: Map<string, P>, iterations = 320): Map<string, P> {
  const pos = new Map<string, P>();
  nodes.forEach((n, i) => {
    const old = seed?.get(n.id);
    if (old) { pos.set(n.id, { x: old.x, y: old.y, vx: 0, vy: 0 }); return; }
    // a new node starts next to something it links to, so the picture grows instead of reshuffling
    const l = links.find((x) => (x.source === n.id && seed?.has(x.target)) || (x.target === n.id && seed?.has(x.source)));
    const near = l ? seed!.get(l.source === n.id ? l.target : l.source) : undefined;
    const a = (i / Math.max(1, nodes.length)) * Math.PI * 2;
    pos.set(n.id, near ? { x: near.x + Math.cos(a) * 40, y: near.y + Math.sin(a) * 40, vx: 0, vy: 0 }
      : { x: W / 2 + Math.cos(a) * 220 + (i % 7), y: H / 2 + Math.sin(a) * 180 + (i % 5), vx: 0, vy: 0 });
  });
  const edges = links.filter((l) => pos.has(l.source) && pos.has(l.target));
  const ps = [...pos.values()];
  for (let it = 0; it < iterations; it++) {
    const t = 1 - it / iterations;
    for (let i = 0; i < ps.length; i++)
      for (let j = i + 1; j < ps.length; j++) {
        const a = ps[i], b = ps[j];
        let dx = a.x - b.x, dy = a.y - b.y;
        const d2 = Math.max(dx * dx + dy * dy, 25);
        const f = 6000 / d2;
        const d = Math.sqrt(d2); dx /= d; dy /= d;
        a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
      }
    for (const e of edges) {
      const a = pos.get(e.source)!, b = pos.get(e.target)!;
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.max(Math.hypot(dx, dy), 1);
      const f = (d - 150) * 0.02;
      a.vx += (dx / d) * f; a.vy += (dy / d) * f; b.vx -= (dx / d) * f; b.vy -= (dy / d) * f;
    }
    for (const p of ps) {
      p.vx += (W / 2 - p.x) * 0.0025; p.vy += (H / 2 - p.y) * 0.0025;
      p.x += Math.max(-30, Math.min(30, p.vx * t)); p.y += Math.max(-30, Math.min(30, p.vy * t));
      p.vx *= 0.5; p.vy *= 0.5;
    }
  }
  return pos;
}

export function GraphPicture() {
  const [data, setData] = useState<GraphData | null>(null);
  const [err, setErr] = useState("");
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [query, setQuery] = useState("");
  const [sel, setSel] = useState<string | null>(null);
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const drag = useRef<{ x: number; y: number; vx: number; vy: number } | null>(null);
  const svg = useRef<SVGSVGElement>(null);

  const load = () => { setErr(""); graphApi.graph().then(setData, (e: Error) => setErr(e.message)); };
  useEffect(load, []);

  const kinds = useMemo(() => {
    const c = new Map<string, number>();
    data?.nodes.forEach((n) => c.set(n.kind, (c.get(n.kind) || 0) + 1));
    return [...c.entries()].sort((a, b) => b[1] - a[1]);
  }, [data]);
  const color = (k: string) => PALETTE[Math.max(0, kinds.findIndex(([x]) => x === k)) % PALETTE.length];

  const nodes = useMemo(() => (data?.nodes || []).filter((n) => !hidden.has(n.kind)), [data, hidden]);
  const ids = useMemo(() => new Set(nodes.map((n) => n.id)), [nodes]);
  const links = useMemo(() => (data?.links || []).filter((l) => ids.has(l.source) && ids.has(l.target)), [data, ids]);
  const pos = useMemo(() => layout(nodes, links), [nodes, links]);
  const byId = useMemo(() => new Map((data?.nodes || []).map((n) => [n.id, n])), [data]);
  const degree = useMemo(() => {
    const d = new Map<string, number>();
    links.forEach((l) => { d.set(l.source, (d.get(l.source) || 0) + 1); d.set(l.target, (d.get(l.target) || 0) + 1); });
    return d;
  }, [links]);
  const q = query.trim().toLowerCase();
  const match = (n: GraphNode) => !q || n.name.toLowerCase().includes(q) || n.summary.toLowerCase().includes(q);
  const near = useMemo(() => {
    if (!sel) return null;
    const s = new Set([sel]);
    links.forEach((l) => { if (l.source === sel) s.add(l.target); if (l.target === sel) s.add(l.source); });
    return s;
  }, [sel, links]);

  if (err) return <section className="card graph-pic"><h3>Graph</h3><p className="error">{err}</p><button className="btn" onClick={load}>Try again</button></section>;
  if (!data) return <section className="card graph-pic"><h3>Graph</h3><p className="muted">Reading the graph…</p></section>;
  if (!data.nodes.length) return <section className="card graph-pic"><h3>Graph</h3><p className="muted">The graph is empty.</p></section>;

  const selNode = sel ? byId.get(sel) : null;
  const selLinks = sel ? data.links.filter((l) => l.source === sel || l.target === sel) : [];

  const onWheel = (e: React.WheelEvent) => {
    const r = svg.current!.getBoundingClientRect();
    const mx = ((e.clientX - r.left) / r.width) * W, my = ((e.clientY - r.top) / r.height) * H;
    const k = Math.min(4, Math.max(0.3, view.k * (e.deltaY < 0 ? 1.15 : 1 / 1.15)));
    setView({ k, x: mx - ((mx - view.x) * k) / view.k, y: my - ((my - view.y) * k) / view.k });
  };

  return (
    <section className="card graph-pic">
      <div className="graph-pic-head">
        <h3>Graph <span className="muted small">· {nodes.length} things, {links.length} links</span></h3>
        <input className="input" placeholder="Find a thing…" value={query} onChange={(e) => setQuery(e.target.value)} />
        <button className="btn" onClick={() => setView({ x: 0, y: 0, k: 1 })}>Fit</button>
        <button className="btn" onClick={load}>Reload</button>
      </div>
      <div className="graph-legend">
        {kinds.map(([k, n]) => (
          <button key={k} className={`legend-chip ${hidden.has(k) ? "off" : ""}`} title={hidden.has(k) ? "Show" : "Hide"}
            onClick={() => setHidden((h) => { const x = new Set(h); x.has(k) ? x.delete(k) : x.add(k); return x; })}>
            <span className="dot" style={{ background: color(k) }} />{k.replace(/([a-z])([A-Z])/g, "$1 $2")} {n}
          </button>
        ))}
      </div>
      <div className="graph-pic-body">
        <svg ref={svg} viewBox={`0 0 ${W} ${H}`} className="graph-svg" onWheel={onWheel}
          onMouseDown={(e) => { drag.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y }; }}
          onMouseMove={(e) => {
            if (!drag.current) return;
            const r = svg.current!.getBoundingClientRect(), s = W / r.width;
            setView((v) => ({ ...v, x: drag.current!.vx + (e.clientX - drag.current!.x) * s, y: drag.current!.vy + (e.clientY - drag.current!.y) * s }));
          }}
          onMouseUp={() => { drag.current = null; }} onMouseLeave={() => { drag.current = null; }}
          onClick={(e) => { if (e.target === svg.current) setSel(null); }}>
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 z" className="graph-arrow" />
            </marker>
          </defs>
          <g transform={`translate(${view.x},${view.y}) scale(${view.k})`}>
            {links.map((l, i) => {
              const a = pos.get(l.source)!, b = pos.get(l.target)!;
              const on = !near || (near.has(l.source) && near.has(l.target) && (l.source === sel || l.target === sel));
              const dx = b.x - a.x, dy = b.y - a.y, d = Math.max(Math.hypot(dx, dy), 1), rb = 7 + Math.min(10, (degree.get(l.target) || 0) * 1.2);
              return (
                <g key={i} className={on ? "" : "faded"}>
                  <line x1={a.x} y1={a.y} x2={b.x - (dx / d) * (rb + 2)} y2={b.y - (dy / d) * (rb + 2)} className="graph-edge" markerEnd="url(#arrow)">
                    <title>{`${byId.get(l.source)?.name} ${l.name} ${byId.get(l.target)?.name}\n${l.fact}`}</title>
                  </line>
                  {sel && on && <text x={(a.x + b.x) / 2} y={(a.y + b.y) / 2 - 3} className="graph-edge-label">{l.name.toLowerCase().replace(/_/g, " ")}</text>}
                </g>
              );
            })}
            {nodes.map((n) => {
              const p = pos.get(n.id)!, r = 7 + Math.min(10, (degree.get(n.id) || 0) * 1.2);
              const dim = (near && !near.has(n.id)) || !match(n);
              return (
                <g key={n.id} className={`graph-node ${dim ? "faded" : ""} ${sel === n.id ? "sel" : ""}`} transform={`translate(${p.x},${p.y})`}
                  onClick={(e) => { e.stopPropagation(); setSel(sel === n.id ? null : n.id); }}>
                  <circle r={r} fill={color(n.kind)} />
                  <text y={r + 12} textAnchor="middle">{n.name.length > 24 ? n.name.slice(0, 23) + "…" : n.name}</text>
                  <title>{`${n.kind}: ${n.name}`}</title>
                </g>
              );
            })}
          </g>
        </svg>
        <aside className="graph-side">
          {selNode ? (
            <>
              <div className="muted small"><span className="dot" style={{ background: color(selNode.kind) }} /> {selNode.kind}</div>
              <h4>{selNode.name}</h4>
              {selNode.summary && <p className="small">{selNode.summary}</p>}
              <div className="muted small">{selLinks.length} link{selLinks.length === 1 ? "" : "s"}</div>
              <ul className="graph-facts">
                {selLinks.map((l, i) => {
                  const out = l.source === selNode.id, other = byId.get(out ? l.target : l.source);
                  return (
                    <li key={i}>
                      <span className="small">{out ? "→" : "←"} <b>{l.name.toLowerCase().replace(/_/g, " ")}</b>{" "}
                        <a href="#" onClick={(e) => { e.preventDefault(); if (other) setSel(other.id); }}>{other?.name}</a></span>
                      {l.fact && <span className="muted small">{l.fact}</span>}
                    </li>
                  );
                })}
              </ul>
            </>
          ) : (
            <p className="muted small">Click a circle to see what it is and every fact linking it. Scroll to zoom, drag to move,
              click a kind above to hide or show it. Bigger circles have more links.</p>
          )}
        </aside>
      </div>
    </section>
  );
}
