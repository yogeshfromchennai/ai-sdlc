import { useEffect, useRef, useState } from "react";
import { enable, KINDS, permission, prefs, savePrefs, show, supported, type Prefs } from "../notify";

/** Header bell: switch desktop notifications on or off and choose what they are for. */
export function NotifyBell() {
  const [p, setP] = useState<Prefs>(prefs());
  const [open, setOpen] = useState(false);
  const [perm, setPerm] = useState(permission());
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const on = () => { setP(prefs()); setPerm(permission()); };
    window.addEventListener("sdlc-notify", on);
    const close = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => { window.removeEventListener("sdlc-notify", on); document.removeEventListener("mousedown", close); };
  }, []);
  const active = p.on && perm === "granted";
  const update = (q: Prefs) => { savePrefs(q); setP(q); };

  return (
    <div className="notify" ref={box}>
      <button className={`theme-switch notify-bell ${active ? "on" : ""}`} onClick={() => setOpen(!open)}
        aria-label="Notifications" title={active ? "Notifications on" : "Notifications off"}>
        {active ? "🔔" : "🔕"}
      </button>
      {open && (
        <div className="notify-pop panel" role="dialog" aria-label="Notification settings">
          <div className="notify-head">
            <b>Desktop notifications</b>
            {supported() && (
              <label className="switch">
                <input type="checkbox" checked={active} disabled={perm === "denied"}
                  onChange={async (e) => { if (e.target.checked) { await enable(); setPerm(permission()); setP(prefs()); } else update({ ...p, on: false }); }} />
                <span>{active ? "On" : "Off"}</span>
              </label>
            )}
          </div>
          {!supported() && <p className="muted small">This browser can't show notifications.</p>}
          {perm === "denied" && (
            <p className="error small">Notifications are blocked for this site. Allow them in the browser's site settings (the icon left of the address), then reload.</p>
          )}
          <p className="muted small">Like Claude Code's ping when it's done: get a desktop notification while the dashboard is open in a tab, even in the background.</p>
          <fieldset disabled={!active}>
            {KINDS.map(({ kind, label }) => (
              <label key={kind} className="notify-row">
                <input type="checkbox" checked={p.kinds[kind]} onChange={(e) => update({ ...p, kinds: { ...p.kinds, [kind]: e.target.checked } })} />
                {label}
              </label>
            ))}
            <hr />
            <label className="notify-row">
              <input type="checkbox" checked={p.onlyAway} onChange={(e) => update({ ...p, onlyAway: e.target.checked })} />
              Only when I'm not looking at the dashboard
            </label>
            <label className="notify-row">
              <input type="checkbox" checked={p.sound} onChange={(e) => update({ ...p, sound: e.target.checked })} />
              Play a short sound
            </label>
            <button className="btn small" onClick={() => show("done", "✅ Test notification", "Notifications from the Agentic SDLC dashboard work.", undefined, "sdlc-test", true)}>
              Send a test notification
            </button>
          </fieldset>
        </div>
      )}
    </div>
  );
}
