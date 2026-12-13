import { useState } from "react";
import { codersApi, type Coders } from "../api";

const MAX = 8;

/** A choice of how many coder agents work on one item at once; null follows the project default. */
export function CodersSelect({ value, fallback, onChange, disabled, id }: {
  value: number | null; fallback: number; onChange: (v: number | null) => void; disabled?: boolean; id?: string;
}) {
  return (
    <select id={id} className="coders-select" value={value ?? ""} disabled={disabled}
      onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      <option value="">Project default ({fallback})</option>
      {Array.from({ length: MAX }, (_, i) => i + 1).map((n) => (
        <option key={n} value={n}>{n} {n === 1 ? "coder (one task at a time)" : "coders at once"}</option>
      ))}
    </select>
  );
}

/** Work item: how many tasks are coded in parallel. Takes effect from the next task the agents start. */
export function CodersLine({ id, coders, done }: { id: string; coders: Coders; done: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const change = (v: number | null) => {
    setBusy(true);
    setErr("");
    codersApi.setItem(id, v).then(done, (e: Error) => setErr(e.message)).finally(() => setBusy(false));
  };
  return (
    <div className="git-line coders-line">
      <label htmlFor={`coders-${id}`} className="dl-label">Parallel coders</label>
      <div className="dl-val">
        <CodersSelect id={`coders-${id}`} value={coders.own} fallback={coders.default} onChange={change} disabled={busy} />
        <span className="dl-note muted small">Fewer is slower but uses less of your usage limit. Applies from the next task started.</span>
        {err && <span className="error dl-note">{err}</span>}
      </div>
    </div>
  );
}
