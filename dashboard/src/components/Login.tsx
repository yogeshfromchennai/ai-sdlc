import { useState } from "react";
import { sessionApi } from "../api";
import { ThemeSwitch } from "./ThemeSwitch";
import { Logo } from "./Logo";

/** Sign-in screen. On the very first visit it creates the dashboard's first account instead. */
export function Login({ setup, onSignedIn }: { setup: boolean; onSignedIn: (user: string) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  // the choice is remembered in this browser (not the password), so the box stays ticked next time
  const [remember, setRemember] = useState(() => localStorage.getItem("sdlc-remember") === "1");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    if (setup && password !== confirm) return setErr("The two passwords do not match");
    setBusy(true);
    localStorage.setItem("sdlc-remember", remember ? "1" : "0");
    (setup ? sessionApi.setup : sessionApi.login)(username, password, remember)
      .then((r) => onSignedIn(r.user), (e: Error) => { setErr(e.message); setPassword(""); setConfirm(""); })
      .finally(() => setBusy(false));
  };

  return (
    <div className="login-page">
      <div className="login-theme"><ThemeSwitch /></div>
      <form className="panel login-card" onSubmit={submit}>
        <div className="brand"><Logo size={28} />AI-SDLC</div>
        <p className="muted small">Fork maintained by Yogeshwaran Magesh (@yogeshfromchennai)</p>
        <h1>{setup ? "Create your account" : "Sign in"}</h1>
        <p className="muted small">
          {setup ? "This is the first visit: choose the user name and password that will protect this dashboard."
            : "Sign in to see the work items and run the agents."}
        </p>
        <label>User name
          <input autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
        </label>
        <label>Password
          <input type="password" autoComplete={setup ? "new-password" : "current-password"} value={password}
            onChange={(e) => setPassword(e.target.value)} required minLength={setup ? 8 : undefined} />
        </label>
        {setup && (
          <label>Confirm password
            <input type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
          </label>
        )}
        <label className="login-remember" title="Stay signed in on this browser for 30 days, even when the dashboard restarts">
          <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          <span>Remember me for 30 days<span className="muted small"> · don't tick on a shared computer</span></span>
        </label>
        {err && <div className="error" role="alert">{err}</div>}
        <button className="btn primary" type="submit" disabled={busy || !username || !password}>
          {busy ? "Please wait…" : setup ? "Create account and sign in" : "Sign in"}
        </button>
        {setup && <p className="muted small">At least 8 characters. Stored only as a salted hash on this computer.</p>}
      </form>
    </div>
  );
}
