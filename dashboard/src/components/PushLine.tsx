import { useState } from "react";
import { repoApi, type BranchGit } from "../api";

/** Work item: its sdlc/REQ-xxx branch, how many commits are not on the push remote, and a Push button. */
export function PushLine({ id, git, autoPush, done }: { id: string; git: BranchGit; autoPush: boolean; done: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const push = () => {
    setBusy(true);
    setErr("");
    setMsg("");
    repoApi.push(id).then((r) => { setMsg(`Pushed ${r.branch} to ${r.remote} at ${r.head}.`); done(); },
      (e: Error) => setErr(e.message)).finally(() => setBusy(false));
  };
  const state = git.ahead > 0
    ? `${git.ahead} commit${git.ahead === 1 ? "" : "s"} not pushed to ${git.remote}`
    : git.on_remote ? `up to date on ${git.remote}` : `nothing to push to ${git.remote}`;
  return (
    <div className="git-line">
      <span className="dl-label">Branch</span>
      <div className="dl-val">
      <code className="branch-chip">⎇ {git.branch} · {git.head}</code>
      <span className={git.ahead > 0 ? "" : "muted"}>{state}</span>
      {autoPush && <span className="fact-chip ok">auto-push on</span>}
      {git.ahead > 0 && (
        <button className="btn" disabled={busy} onClick={push}>{busy ? "Pushing…" : `⬆ Push to ${git.remote}`}</button>
      )}
      {msg && <span className="ok-note small dl-note">{msg}</span>}
      {err && <span className="error dl-note">{err}</span>}
      </div>
    </div>
  );
}
