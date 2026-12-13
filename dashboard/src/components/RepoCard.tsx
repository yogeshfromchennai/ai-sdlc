import { useEffect, useState } from "react";
import { repoApi, type RepoInfo } from "../api";

/** Home: which repository the agents push work-item branches to, and whether they push when a run ends. */
export function RepoCard() {
  const [info, setInfo] = useState<RepoInfo | null>(null);
  const [adding, setAdding] = useState(false);
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => { repoApi.info().then(setInfo, (e: Error) => setErr(e.message)); }, []);

  const save = (body: Parameters<typeof repoApi.select>[0], done: string) => {
    setBusy(true);
    setErr("");
    setNote("");
    repoApi.select(body).then((r) => {
      setInfo(r);
      setNote(done.replace("{remote}", r.remote));
      setAdding(false);
      setUrl("");
      setName("");
    }, (e: Error) => setErr(e.message)).finally(() => setBusy(false));
  };

  if (!info) return err ? <section className="panel repo-card"><div className="error">{err}</div></section> : null;
  if (!info.git) {
    return (
      <section className="panel repo-card">
        <h2>Repository</h2>
        <div className="muted">{info.root} is not a git repository, so agents cannot push.</div>
      </section>
    );
  }

  return (
    <section className="panel repo-card">
      <div className="team-head">
        <h2>Repository</h2>
        <span className="muted small">where agents push work-item branches</span>
      </div>
      <div className="repo-row"><span className="repo-label">Folder</span><code>{info.root}</code>
        {info.branch && <span className="fact-chip">on {info.branch}</span>}</div>
      <div className="repo-row">
        <span className="repo-label">Push to</span>
        <select value={info.remote_missing ? "" : info.remote} disabled={busy}
          onChange={(e) => e.target.value === "__add" ? setAdding(true)
            : save({ remote: e.target.value }, "Agents now push to {remote}.")}>
          {info.remote_missing && <option value="">{info.remote} (missing: pick or add one)</option>}
          {info.remotes.map((r) => <option key={r.name} value={r.name}>{r.name} — {r.url}</option>)}
          <option value="__add">+ Add a git URL…</option>
        </select>
      </div>
      {info.push_url && (
        <div className="repo-row"><span className="repo-label">Git URL</span>
          <a href={info.push_url.replace(/^git@([^:]+):/, "https://$1/").replace(/\.git$/, "")}
            target="_blank" rel="noreferrer"><code>{info.push_url}</code> ↗</a></div>
      )}
      {adding && (
        <div className="repo-add">
          <input type="text" placeholder="https://github.com/owner/repo.git" value={url} autoFocus
            onChange={(e) => setUrl(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && url.trim()) save({ url, name: name || undefined }, "Agents now push to {remote}."); }} />
          <input type="text" placeholder="remote name (optional)" value={name} onChange={(e) => setName(e.target.value)} />
          <button className="btn primary" disabled={busy || !url.trim()}
            onClick={() => save({ url, name: name || undefined }, "Agents now push to {remote}.")}>
            {busy ? "Checking access…" : "Use this URL"}</button>
          <button className="btn" disabled={busy} onClick={() => { setAdding(false); setErr(""); }}>Cancel</button>
          <div className="muted small">The URL is checked with your git credentials before it is used. No usernames or
            tokens in the URL.</div>
        </div>
      )}
      <label className="repo-row repo-auto">
        <input type="checkbox" checked={info.auto_push} disabled={busy}
          onChange={(e) => save({ auto_push: e.target.checked },
            e.target.checked ? "Branches will push to {remote} when an agent run ends." : "Auto-push is off.")} />
        <span>Push the work item's branch automatically when an agent run ends</span>
      </label>
      <label className="repo-row repo-auto">
        <input type="checkbox" checked={info.auto_pr} disabled={busy}
          onChange={(e) => save({ auto_pr: e.target.checked },
            e.target.checked ? "A pull request opens (or updates) when an agent run ends." : "Auto pull requests are off.")} />
        <span>Open or update the work item's pull request when an agent run ends</span>
      </label>
      <label className="repo-row repo-auto">
        <input type="checkbox" checked={info.auto_merge} disabled={busy}
          onChange={(e) => save({ auto_merge: e.target.checked },
            e.target.checked ? "Pull requests merge after your Release approval when they have no conflicts." : "Auto-merge is off.")} />
        <span>Merge the pull request after your Release approval, if it has no conflicts</span>
      </label>
      <div className="muted small">Only <code>sdlc/REQ-xxx</code> branches are pushed; base branches change only through
        pull requests you merge.</div>
      {note && <div className="ok-note small">{note}</div>}
      {err && <div className="error">{err}</div>}
    </section>
  );
}
