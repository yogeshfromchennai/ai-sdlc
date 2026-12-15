import { useEffect, useState } from "react";
import { connectorsApi, type Connector } from "../api";

type Note = { ok: boolean; text: string };

/** Jira, GitHub, agent CLIs and Potpie. Secrets are write-only: they go to the computer's credential store. */
export function Connectors() {
  const [list, setList] = useState<Connector[] | null>(null);
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { connectorsApi.all().then(setList, (e: Error) => setNote({ ok: false, text: e.message })); }, []);

  const fromEnv = (list ?? []).flatMap((c) => c.fields).filter((f) => f.source === "env").length;
  const importAll = () => {
    setBusy(true);
    connectorsApi.importEnv()
      .then((r) => { setList(r.connectors); setNote({ ok: true, text: `${r.imported} values saved here. They no longer need the env file.` }); },
        (e: Error) => setNote({ ok: false, text: e.message }))
      .finally(() => setBusy(false));
  };
  return (
    <section>
      <h2 className="lib-h2">Connectors</h2>
      <p className="muted small">
        For this PC, used straight away. Tokens and passwords are kept in the computer's credential store
        (Windows Credential Manager) and are never shown again.
      </p>
      {fromEnv > 0 && (
        <div className="set-note conn-import">
          <span>{fromEnv} value{fromEnv === 1 ? " comes" : "s come"} from the env file or environment.</span>
          <button className="btn small" disabled={busy} onClick={importAll}>{busy ? "Moving…" : "Move into Settings"}</button>
        </div>
      )}
      {note && <div role="status" className={note.ok ? "conn-ok small" : "error"}>{note.text}</div>}
      <div className="conn-grid">{(list ?? []).map((c) => <Card key={c.name} c={c} saved={setList} />)}</div>
    </section>
  );
}

function Card({ c, saved }: { c: Connector; saved: (l: Connector[]) => void }) {
  const [edit, setEdit] = useState<Record<string, string>>({});
  const [clear, setClear] = useState<string[]>([]);
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState<Note | null>(null);
  const changes = Object.fromEntries(c.fields
    .filter((f) => edit[f.key]?.trim() && edit[f.key].trim() !== f.value).map((f) => [f.key, edit[f.key]]));
  // emptying a plain field that was saved here removes it
  const emptied = c.fields.filter((f) => f.kind !== "secret" && f.source === "settings"
    && edit[f.key] !== undefined && !edit[f.key].trim()).map((f) => f.key);
  const removed = [...clear, ...emptied];
  const dirty = Object.keys(changes).length > 0 || removed.length > 0;

  const test = async () => {
    setBusy("test"); setNote(null);
    try {
      const r = await connectorsApi.test(c.name);
      setNote({ ok: r.ok, text: r.detail });
    } catch (e) { setNote({ ok: false, text: (e as Error).message }); }
    setBusy("");
  };
  const save = async () => {
    setBusy("save"); setNote(null);
    try {
      saved(await connectorsApi.save(c.name, changes, removed));
      setEdit({}); setClear([]);
    } catch (e) {
      setNote({ ok: false, text: (e as Error).message });
      setBusy("");
      return;
    }
    if (c.name === "potpie") { // it restarts in the background after a change, so an immediate check would fail
      setNote({ ok: true, text: "Saved. Potpie is restarting; test it in a few seconds." });
      setBusy("");
    } else await test();
  };
  return (
    <form className="panel conn-card" autoComplete="off" onSubmit={(e) => { e.preventDefault(); if (dirty && !busy) save(); }}>
      <div><b>{c.title}</b><div className="muted small">{c.text}</div></div>
      {c.fields.map((f) => (
        <label key={f.key} className="conn-field">
          <span>
            {f.label}{f.optional && <span className="muted small"> · optional</span>}
            {f.source && <span className="muted small conn-source">
              {removed.includes(f.key) ? "will be removed" : f.source === "settings" ? "saved" : "from env file"}</span>}
          </span>
          <span className="conn-input">
            <input type={f.kind === "secret" ? "password" : "text"} autoComplete={f.kind === "secret" ? "new-password" : "off"}
              spellCheck={false} value={edit[f.key] ?? f.value}
              placeholder={f.kind !== "secret" ? f.hint : f.set ? "Set. Type to replace it" : "Not set"}
              onChange={(e) => { setEdit({ ...edit, [f.key]: e.target.value }); setClear(clear.filter((k) => k !== f.key)); }} />
            {f.kind === "secret" && f.source === "settings" && !clear.includes(f.key) && (
              <button type="button" className="link small"
                onClick={() => { setClear([...clear, f.key]); setEdit({ ...edit, [f.key]: "" }); }}>Remove</button>
            )}
          </span>
          {f.kind === "secret" && <span className="muted small">{f.hint}</span>}
        </label>
      ))}
      <div className="conn-actions">
        <button type="submit" className="btn small primary" disabled={!dirty || !!busy}>{busy === "save" ? "Saving…" : "Save"}</button>
        <button type="button" className="btn small" disabled={dirty || !!busy} title={dirty ? "Save first" : ""}
          onClick={test}>{busy === "test" ? "Testing…" : "Test"}</button>
      </div>
      {note && <div role="status" className={`small ${note.ok ? "conn-ok" : "jira-err"}`}>{note.ok ? "✓ " : "✗ "}{note.text}</div>}
    </form>
  );
}
