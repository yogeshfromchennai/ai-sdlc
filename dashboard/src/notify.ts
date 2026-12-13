import type { SdlcEvent } from "./api";

/** Desktop notifications, like Claude Code's "done" ping: the dashboard tells you when agents finish, when a
 *  review waits for you, and when something blocks. Settings are kept in this browser. Notifications work while
 *  the dashboard is open in a tab (it may be in the background or minimised). */

export type Kind = "done" | "approval" | "blocked" | "conflicts";
export const KINDS: { kind: Kind; label: string }[] = [
  { kind: "done", label: "Agents finished or paused" },
  { kind: "approval", label: "A review or decision waits for you" },
  { kind: "blocked", label: "A task, check or push failed" },
  { kind: "conflicts", label: "A pull request has conflicts" },
];

export interface Prefs { on: boolean; kinds: Record<Kind, boolean>; sound: boolean; onlyAway: boolean }
const KEY = "sdlc-notify";
const DEFAULT: Prefs = { on: false, kinds: { done: true, approval: true, blocked: true, conflicts: true }, sound: true, onlyAway: true };

export function prefs(): Prefs {
  try {
    const p = JSON.parse(localStorage.getItem(KEY) || "{}");
    return { ...DEFAULT, ...p, kinds: { ...DEFAULT.kinds, ...(p.kinds || {}) } };
  } catch {
    return DEFAULT;
  }
}
export function savePrefs(p: Prefs): void {
  localStorage.setItem(KEY, JSON.stringify(p));
  window.dispatchEvent(new Event("sdlc-notify"));
}

export const supported = () => typeof window !== "undefined" && "Notification" in window;
export const permission = (): NotificationPermission | "unsupported" => (supported() ? Notification.permission : "unsupported");

export async function enable(): Promise<boolean> {
  if (!supported()) return false;
  const p = Notification.permission === "granted" ? "granted" : await Notification.requestPermission();
  savePrefs({ ...prefs(), on: p === "granted" });
  return p === "granted";
}

let opener: (req: string) => void = () => undefined;
/** What clicking a notification does: the app passes a function that opens the work item. */
export const onOpen = (fn: (req: string) => void) => { opener = fn; };

function chime(): void {
  try {
    const ctx = new AudioContext();
    [880, 1320].forEach((f, i) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.frequency.value = f;
      o.type = "sine";
      g.gain.setValueAtTime(0.0001, ctx.currentTime + i * 0.14);
      g.gain.exponentialRampToValueAtTime(0.12, ctx.currentTime + i * 0.14 + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.14 + 0.25);
      o.connect(g).connect(ctx.destination);
      o.start(ctx.currentTime + i * 0.14);
      o.stop(ctx.currentTime + i * 0.14 + 0.3);
    });
    setTimeout(() => ctx.close(), 1000);
  } catch { /* no audio: the notification still shows */ }
}

/** Show one notification now, if switched on and allowed. `tag` collapses duplicates (e.g. two open tabs). */
export function show(kind: Kind, title: string, body: string, req?: string, tag?: string, force = false): void {
  const p = prefs();
  if (!force && (!p.on || !p.kinds[kind])) return;
  if (!force && p.onlyAway && document.visibilityState === "visible" && document.hasFocus()) return;
  if (permission() !== "granted") return;
  const n = new Notification(title, { body: body.length > 180 ? body.slice(0, 177) + "…" : body, tag });
  n.onclick = () => { window.focus(); if (req) opener(req); n.close(); };
  if (p.sound) chime();
}

const first = (s?: string) => (s || "").split("\n")[0];

/** Turn one live event into a notification, if it is one of the kinds people want to hear about. */
export function fromEvent(e: SdlcEvent): void {
  if (Date.now() - new Date(e.ts).getTime() > 120_000) return; // replayed history, not news
  const req = e.req || "";
  const tag = `${e.event}-${req}-${e.task || ""}-${e.ts}`;
  switch (e.event) {
    case "run_finished":
      if (e.status === "failed") return show("blocked", `❌ ${req}: agent run failed`, first(e.detail) || "Open the run log to see why.", req, tag);
      return show("done", e.status === "paused" ? `⏸ ${req}: agents paused` : `✅ ${req}: agents finished`,
        e.status === "paused" ? "They stopped after their current step. Resume when you're ready." : first(e.detail) || "The run ended.", req, tag);
    case "gate_waiting":
      return show("approval", `👀 ${req}: ${e.stage ?? "stage"} waits for your review`, first(e.detail) || "Approve or send it back.", req, tag);
    case "human_needed":
      return show("approval", `✋ ${req} needs you`, first(e.detail), req, tag);
    case "task_fail":
      return show("blocked", `⚠ ${req}/${e.task}: task ${e.status === "blocked" ? "blocked" : "failed"}`, first(e.detail), req, tag);
    case "checks_run":
      if (e.status === "failed") show("blocked", `⚠ ${req}: checks failed`, first(e.detail), req, tag);
      return;
    case "push_failed":
      return show("blocked", `⚠ ${req}: push to GitHub failed`, first(e.detail), req, tag);
  }
}

/** Pull requests are checked by polling, so conflicts are announced once per PR and commit. */
export function conflicts(req: string, pr: number, head: string): void {
  const key = `sdlc-notified-conflict-${req}-${pr}-${head}`;
  if (sessionStorage.getItem(key)) return;
  sessionStorage.setItem(key, "1");
  show("conflicts", `⚔ ${req}: pull request #${pr} has conflicts`, "Resolve them on GitHub or locally, then push.", req, key);
}
