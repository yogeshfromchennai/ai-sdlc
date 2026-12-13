import { useEffect, useState } from "react";
import { repoApi, type PrStatus } from "../api";
import { conflicts } from "../notify";

/** Work item: its pull request as GitHub sees it now, with Open PR and Merge buttons. */
export function PrLine({ id, hasBranch, autoMerge, done }: { id: string; hasBranch: boolean; autoMerge: boolean; done: () => void }) {
  const [st, setSt] = useState<PrStatus | null>(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [checking, setChecking] = useState(false);
  const [checkedAt, setCheckedAt] = useState(0);
  const [, tick] = useState(0);
  const load = () => {
    setChecking(true);
    return repoApi.prStatus(id).then((v) => { setSt(v); setErr(""); setCheckedAt(Date.now()); }, (e: Error) => setErr(e.message))
      .finally(() => setChecking(false));
  };
  useEffect(() => {
    load();
    // GitHub works out conflicts in the background, so check again every minute while the item is open
    const poll = window.setInterval(() => { if (document.visibilityState === "visible") load(); }, 60_000);
    const clock = window.setInterval(() => tick((n) => n + 1), 15_000);
    return () => { window.clearInterval(poll); window.clearInterval(clock); };
  }, [id]);
  const ago = checkedAt ? Math.round((Date.now() - checkedAt) / 1000) : 0;
  const when = !checkedAt ? "" : ago < 10 ? "checked just now" : ago < 60 ? `checked ${ago}s ago` : `checked ${Math.round(ago / 60)} min ago`;
  const refresh = (
    <span className="pr-refresh">
      <button className="btn small" disabled={checking} onClick={load} title="Ask GitHub for the pull request's state now">
        {checking ? "Checking…" : "⟳ Check again"}</button>
      {when && <span className="muted small">{when}</span>}
    </span>
  );
  const act = (what: string, call: () => Promise<unknown>) => {
    setBusy(what);
    setErr("");
    call().then(() => { load(); done(); }, (e: Error) => setErr(e.message)).finally(() => setBusy(""));
  };
  // announce conflicts once per pull request per browser session (PR state is polled, there is no event for it)
  useEffect(() => {
    if (st?.pr && st.conflicts && st.state === "OPEN") conflicts(id, st.pr.number, "open");
  }, [id, st]);
  if (!st) return null;
  const pr = st.pr;
  if (!pr) {
    if (!hasBranch) return null;
    return (
      <div className="git-line">
        <span className="dl-label">Pull request</span>
        <div className="dl-val">
          <span className="muted">None yet</span>
          <button className="btn" disabled={!!busy} onClick={() => act("open", () => repoApi.openPr(id))}>
            {busy === "open" ? "Opening…" : "Open pull request"}</button>
          {refresh}
          {err && <span className="error dl-note">{err}</span>}
        </div>
      </div>
    );
  }
  const merged = st.state === "MERGED" || pr.merged;
  const label = merged ? "Merged" : st.state === "CLOSED" ? "Closed" : st.conflicts ? "Conflicts"
    : st.can_merge ? (st.draft ? "Draft · no conflicts" : "Ready · no conflicts") : st.error ? "Status unknown" : "Checking…";
  const tone = merged ? "ok" : st.conflicts || st.state === "CLOSED" ? "bad" : st.can_merge ? "ok" : "wait";
  return (
    <div className="git-line">
      <span className="dl-label">Pull request</span>
      <div className="dl-val">
      <a href={pr.url} target="_blank" rel="noreferrer">#{pr.number} on GitHub ↗</a>
      <span className={`fact-chip ${tone}`}>{label}</span>
      {!merged && st.can_merge && (
        <button className="btn" disabled={!!busy} onClick={() => act("merge", () => repoApi.merge(id))}
          title="Merge into the base branch now">{busy === "merge" ? "Merging…" : "Merge"}</button>
      )}
      {!merged && st.state === "OPEN" && (
        <button className="btn" disabled={!!busy} onClick={() => act("open", () => repoApi.openPr(id))}
          title="Push the latest work and refresh the PR description">{busy === "open" ? "Updating…" : "Update PR"}</button>
      )}
      {refresh}
      {st.conflicts && <span className="dl-note small bad-note">Resolve the conflicts on GitHub or locally, then push.</span>}
      {!merged && autoMerge && <span className="dl-note muted small">Merges automatically after your Release approval.</span>}
      {st.error && <span className="error dl-note">{st.error}</span>}
      {err && <span className="error dl-note">{err}</span>}
      </div>
    </div>
  );
}
