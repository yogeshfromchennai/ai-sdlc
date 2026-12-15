"""Start `/sdlc-run <REQ>` as a headless Claude Code process from the dashboard.

One run per work item at a time. Output goes to .sdlc/run/logs/<run-id>.log; start and finish are
written to the event log so every open dashboard sees them. Gates stay human: the plugin's guard
hook still denies `sdlc approve` inside the run.
"""

import json
import os
import shlex
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import sys

from .. import config, events, gitops, release, state
from ..loop_agents import DEFAULTS
from ..state import UI_FRAMEWORKS
from . import localplugin

# Dependency work (upgrades, adding a library) needs the package manager's own commands, not only the project's
# configured ones. Only these subcommands: nothing that publishes, logs in or changes global state.
# Build wrappers committed in a repo: safe to run with any goal, unlike a global mvn/gradle install.
WRAPPERS = {"mvnw", "mvnw.cmd", "gradlew", "gradlew.bat"}

PACKAGE_MANAGER_COMMANDS = {
    "uv": ("uv lock", "uv add", "uv remove", "uv sync", "uv tree", "uv pip list", "uv pip show"),
    "npm": ("npm install", "npm ci", "npm uninstall", "npm ls", "npm outdated", "npm view"),
    "pnpm": ("pnpm install", "pnpm add", "pnpm remove", "pnpm ls", "pnpm outdated"),
    "yarn": ("yarn install", "yarn add", "yarn remove", "yarn list", "yarn outdated"),
    "poetry": ("poetry lock", "poetry add", "poetry remove", "poetry install", "poetry show"),
    "pip": ("pip install", "pip list", "pip show", "pip index versions"),
}

from ..paths import plugin_dir

DEFAULT_PLUGIN_DIR = plugin_dir()


@dataclass
class Run:
    id: str
    req: str
    command: list[str]
    log: str
    started: str
    pid: int | None = None
    status: str = "running"  # running | finished | failed | stopped
    exit_code: int | None = None
    ended: str | None = None
    cost_usd: float | None = None
    error: str | None = None  # why it failed, in words a person can act on
    summary: str | None = None  # the run's own last words: where it stopped and why
    session_id: str | None = None  # Claude Code's conversation, so a paused run can be resumed
    resumed_from: str | None = None
    _proc: subprocess.Popen | None = field(default=None, repr=False)

    def public(self) -> dict[str, Any]:
        d = {k: getattr(self, k) for k in ("id", "req", "log", "started", "pid", "status", "exit_code", "ended",
                                           "cost_usd", "error", "summary", "session_id", "resumed_from")}
        d["command"] = shlex.join(self.command)
        return d


class Runner:
    def __init__(self, root: Path, cfg_loader):
        self.root = root
        self.cfg = cfg_loader
        self.runs: dict[str, Run] = {}
        self.lock = threading.Lock()
        self.logs = root / ".sdlc" / "run" / "logs"
        self._load_past()

    def _load_past(self) -> None:
        """Runs from earlier dashboard sessions, from their logs, so an item still shows how its last run ended."""
        if not self.logs.exists():
            return
        for log in sorted(self.logs.glob("REQ-*.log")):
            run_id = log.stem
            req = "-".join(run_id.split("-")[:2])
            text = log.read_text(errors="replace")
            result = next((json.loads(ln) for ln in reversed(text.splitlines())
                           if '"type":"result"' in ln.replace(" ", "") and ln.startswith("{")), None)
            ended = events.now() if result is None else None
            stamp = run_id.split("-", 2)[2]  # 20261027-203814, local time when the run started
            from datetime import datetime, timezone

            # the same form as events.now() (UTC), so past and new runs sort together
            started = datetime.strptime(stamp, "%Y%m%d-%H%M%S").astimezone(timezone.utc).isoformat(timespec="seconds")
            status = "stopped" if result is None else "failed" if result.get("is_error") else "finished"
            if result is None and (log.with_suffix(".paused")).exists():
                status = "paused"
            run = Run(run_id, req, [], str(log.relative_to(self.root)), started, status=status,
                      ended=ended or started, cost_usd=reported_cost(log))
            run.summary = final_words(log)
            run.session_id = session_of(log)
            if status == "failed":
                run.error = failure_reason(log)
            self.runs[run_id] = run

    def command(self, req: str, resume: str | None = None) -> list[str]:
        """The headless Claude Code call. SDLC_CLAUDE_BIN overrides the binary (tests use a fake)."""
        binary = os.environ.get("SDLC_CLAUDE_BIN", "claude")
        cfg = self.cfg()
        cmds = [*(cfg.get("stack", {}).get("commands") or {}).values(),
                *(v for c in config.components(cfg) for v in c["commands"].values()),
                *(v for name, e in release.environments(cfg).items() if not release.human_only(cfg, name)
                  for v in [e.get("deploy"), e.get("rollback"), *(e.get("smoke") or [])] if v)]
        blocked = set(release.guard_rules(cfg)["commands"])  # production commands are never allowed headless
        cmds = [c for c in cmds if c not in blocked]
        # Verification starts the app and calls it, and docs export the API spec: allow the project's own
        # runner prefix (e.g. "uv run", "npm run") and curl, nothing broader.
        runners = sorted({" ".join(c.split()[:2]) for c in cmds if len(c.split()) > 1 and c.split()[1] == "run"})
        allowed = ["Read", "Grep", "Glob", "Edit", "Write", "Agent", "Bash(sdlc:*)", "Bash(git:*)", "Bash(curl:*)",
                   "Bash(ps:*)", "Bash(cd:*)", *(f"Bash({c}:*)" for c in dict.fromkeys(cmds)),
                   *(f"Bash({r}:*)" for r in runners)]
        # A build wrapper the project ships (mvnw, gradlew) may be run with any arguments and in the forms agents
        # type from a module or worktree folder (./mvnw.cmd, .\mvnw.cmd), not only the exact configured line.
        wrappers = sorted({c.split()[0].lstrip("./\\") for c in cmds if c.split()
                           and c.split()[0].lstrip("./\\").lower() in WRAPPERS and c.split()[0] not in blocked})
        wrappers = sorted({v for w in wrappers for v in WRAPPERS if v.split(".")[0] == w.split(".")[0].lower()})
        allowed += [f"Bash({p}{w}:*)" for w in wrappers for p in ("", "./", ".\\")]
        stack = cfg.get("stack", {})
        managers = {stack.get("package_manager")} | {c.get("package_manager") for c in (cfg.get("components") or {}).values()}
        allowed += [f"Bash({c}:*)" for m in sorted(filter(None, managers)) for c in PACKAGE_MANAGER_COMMANDS.get(m, ())]
        if (stack.get("ui") or (stack.get("framework") or "") in UI_FRAMEWORKS
                or any(c["kind"] in ("frontend", "fullstack") for c in config.components(cfg))):
            allowed += ["Bash(npx playwright:*)"]  # browser smoke tests and the UI tester
        # A code graph CLI (e.g. potpie) the agents query for context: integrations.code_graph.commands
        graph = (cfg.get("integrations") or {}).get("code_graph") or {}
        allowed += [f"Bash({c}:*)" for c in graph.get("commands") or [] if c not in blocked]
        no_git = not gitops.available(self.root, cfg)
        if no_git:
            allowed = [t for t in allowed if t != "Bash(git:*)"]
        if os.name == "nt":  # Claude Code's shell tool on Windows without Git Bash is PowerShell
            allowed += [f"PowerShell({t[5:]}" for t in allowed if t.startswith("Bash(")]
        prompt = f"/agentic-sdlc:sdlc-run {req} --auto"
        if resume:  # continue the paused conversation: the orchestrator keeps what it knew
            prompt = (f"You were paused by a person. Continue {prompt} from where you stopped. First run `sdlc next {req}` "
                      "to see the current state; sub-agents that were interrupted did not finish, so start them again.")
        cmd = [binary, "-p", prompt, "--output-format", "stream-json", "--verbose",
               "--permission-mode", "acceptEdits", "--allowedTools", *allowed]
        if resume:
            cmd += ["--resume", resume]
        found = plugin_dir()
        if found.exists():
            if os.name == "nt" or no_git:  # adapt hooks and playbook to this machine (see localplugin)
                found = localplugin.build(self.root, found, no_git)
            cmd += ["--plugin-dir", str(found)]
        cmd += ["--model", os.environ.get("SDLC_RUN_MODEL") or config.orchestrator_model(cfg)]
        return cmd

    def active(self, req: str) -> Run | None:
        return next((r for r in self.runs.values() if r.req == req and r.status == "running"), None)

    def start(self, req: str, resume: str | None = None) -> Run:
        with self.lock:
            if self.active(req):
                raise RuntimeError(f"Agents are already running for {req}")
            self.logs.mkdir(parents=True, exist_ok=True)
            run_id = f"{req}-{time.strftime('%Y%m%d-%H%M%S')}"
            log = self.logs / f"{run_id}.log"
            run = Run(run_id, req, self.command(req, resume), str(log.relative_to(self.root)), events.now())
            run.resumed_from = resume
            f = open(log, "w")
            f.write(f"$ {shlex.join(run.command)}\n\n")
            f.flush()
            env = run_env(run_id)
            loop = config.load(self.root).get("autonomous_loop") or {}
            if loop.get("enabled"):  # one `sdlc loop` call runs for longer than the 10 minutes a command may take
                minutes = (loop.get("limits") or {}).get("max_run_minutes", DEFAULTS["max_run_minutes"])
                wanted = int((minutes + 5) * 60_000)
                current = env.get("BASH_MAX_TIMEOUT_MS", "")
                env["BASH_MAX_TIMEOUT_MS"] = str(max(wanted, int(current) if current.isdigit() else 0))
            try:
                group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
                         else {"start_new_session": True})
                proc = subprocess.Popen(run.command, cwd=self.root, stdout=f, stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL, env=env, **group)
            except OSError as e:
                f.close()
                raise RuntimeError(f"Could not start Claude Code ({run.command[0]}): {e}") from e
            run.pid, run._proc = proc.pid, proc
            self.runs[run_id] = run
        events.emit(self.root, "run_started", req=req, status="running", run=run_id,
                    detail=f"resumed /sdlc-run {req} from dashboard" if resume else f"/sdlc-run {req} from dashboard")
        threading.Thread(target=self._wait, args=(run, f), daemon=True).start()
        return run

    def _wait(self, run: Run, f) -> None:
        code = run._proc.wait()
        f.close()
        with self.lock:
            run.exit_code, run.ended = code, events.now()
            if run.status == "running":
                run.status = "finished" if code == 0 else "failed"
        run.cost_usd = reported_cost(self.root / run.log)
        if run.status == "failed":
            run.error = failure_reason(self.root / run.log)
        run.summary = final_words(self.root / run.log)
        run.session_id = session_of(self.root / run.log)
        events.emit(self.root, "run_finished", req=run.req, status=run.status, run=run.id,
                    detail=(run.error or f"exit {code}") + (f" · ${run.cost_usd:.2f}" if run.cost_usd else ""),
                    cost_usd=run.cost_usd)
        self._auto_fix_commits(run.req)
        self._auto_push(run.req)
        self._auto_pr(run.req)
        self.auto_merge_if_ready(run.req)
        self.update_code_graph(run.req)

    def update_code_graph(self, req: str, by: str = "auto") -> bool:
        """Record what the run built in the code graph (Potpie), in the background so nothing waits for it."""
        from .. import codegraph
        try:
            if not codegraph.enabled(self.cfg()):
                return False
        except Exception:
            return False
        import threading
        threading.Thread(target=codegraph.update_from_branch, args=(self.root, req, run_env(f"codegraph-{req}"), by),
                         daemon=True).start()
        return True

    def _auto_fix_commits(self, req: str) -> None:
        """After a run: give commit titles the work-item ID (and drop agent working-copy commits). Pushed commits are
        rewritten and force-pushed only when nobody else uses the branch; otherwise the item shows why."""
        from .. import blockers
        try:
            if gitops.git(self.root, "branch", "--show-current", check=False).strip() != f"sdlc/{req}":
                return
            if not blockers.bad_commits(self.root, req) and not blockers.pending_force_push(self.root, req):
                return
            r = blockers.fix_commits(self.root, req)
            events.emit(self.root, "commits_fixed", req=req, by="auto-fix",
                        detail=f"dropped {', '.join(r['dropped']) or 'none'}; reworded {', '.join(r['reworded']) or 'none'}"
                               + (f"; force-pushed (old history in {r['backup']})" if r.get("force_pushed") else ""))
        except Exception as e:
            events.emit(self.root, "commits_fix_skipped", req=req, by="auto-fix", detail=str(e)[:300])

    def _auto_pr(self, req: str) -> None:
        """integrations.auto_pr: open or update the item's pull request after a run that left new work on its
        branch (or when it has no PR yet), the same way `sdlc pr` does."""
        from .. import repo
        try:
            cfg = self.cfg()
            if not repo.auto_pr(cfg):
                return
            st = repo.branch_status(self.root, cfg, req)
            has_pr = bool(state.load(self.root, req).get("pr"))
            if not st or (has_pr and st["ahead"] == 0 and st["on_remote"]):
                return
            out = repo.open_pr(self.root, req)
            events.emit(self.root, "pr_auto", req=req, by="auto-pr",
                        detail=f"{'opened' if out.get('created') else 'updated'} {out.get('pr', '')}".strip())
        except Exception as e:
            events.emit(self.root, "pr_failed", req=req, by="auto-pr", detail=str(e)[:300])

    def auto_merge_if_ready(self, req: str) -> None:
        """integrations.auto_merge: once the Release is approved, merge the item's PR if GitHub reports no
        conflicts. Never earlier, so unfinished work does not reach the base branch."""
        from .. import release, repo
        try:
            cfg = self.cfg()
            item = state.load(self.root, req)
            if not repo.auto_merge(cfg) or not item.get("pr") or item["pr"].get("merged"):
                return
            if (release.go_live(cfg, item, self.root) or {}).get("state") != "ready":
                return
            out = repo.merge_pr(self.root, req)
            state.set_pr(self.root, req, {**item["pr"], "merged": True})
            events.emit(self.root, "pr_merged", req=req, by="auto-merge",
                        detail=f"#{out['number']} merged (no conflicts)" + (" earlier" if out.get("already") else ""))
        except Exception as e:
            events.emit(self.root, "merge_skipped", req=req, by="auto-merge", detail=str(e)[:300])

    def _auto_push(self, req: str) -> None:
        """integrations.auto_push: push the item's sdlc/<REQ> branch after each run, when it has new commits."""
        from .. import repo
        try:
            cfg = self.cfg()
            if not repo.auto_push(cfg):
                return
            st = repo.branch_status(self.root, cfg, req)
            if not st or st["ahead"] == 0:
                return
            out = repo.push(self.root, cfg, req)
            events.emit(self.root, "branch_pushed", req=req, by="auto-push",
                        detail=f"{out['branch']} → {out['remote']} at {out['head']} ({st['ahead']} new commits)")
        except Exception as e:  # a failed push must never break the run bookkeeping
            events.emit(self.root, "push_failed", req=req, by="auto-push", detail=str(e)[:300])

    def stop(self, run_id: str, pause: bool = False) -> Run:
        """Stop a run. Paused: the work so far is kept and Resume continues the same conversation."""
        run = self.runs.get(run_id)
        if not run:
            raise KeyError(run_id)
        if run.status == "running" and run._proc:
            run.status = "paused" if pause else "stopped"
            run.session_id = session_of(self.root / run.log)
            if pause:  # remembered across dashboard restarts
                (self.root / run.log).with_suffix(".paused").write_text(run.session_id or "")
            if os.name == "nt":  # no process groups to signal: end claude and everything it started
                subprocess.run(["taskkill", "/PID", str(run._proc.pid), "/T", "/F"], capture_output=True)
            else:
                try:
                    os.killpg(run._proc.pid, signal.SIGTERM)  # the whole session: claude and its children
                except ProcessLookupError:
                    pass
        return run

    def tail(self, run_id: str, max_bytes: int = 256 * 1024) -> str:
        """The run's log as readable lines (stream-json is turned into text; other lines pass through)."""
        run = self.runs.get(run_id)
        if not run:
            raise KeyError(run_id)
        path = self.root / run.log
        size = path.stat().st_size
        with open(path, "rb") as fh:
            fh.seek(max(0, size - max_bytes))
            raw = fh.read().decode(errors="replace")
        return "\n".join(filter(None, (readable(line) for line in raw.splitlines())))

    def list(self) -> list[dict[str, Any]]:
        return [r.public() for r in sorted(self.runs.values(), key=lambda r: r.started, reverse=True)]


def run_env(run_id: str) -> dict[str, str]:
    """The environment for a headless run. SDLC_RUN_AUTH=login drops ANTHROPIC_API_KEY so Claude Code uses the
    claude.ai login (for a shell that has an old or wrong key set)."""
    env = {**os.environ, "SDLC_DASHBOARD_RUN": run_id}
    scripts = str(Path(sys.executable).parent)  # so agents' `sdlc ...` finds this install's CLI
    if scripts not in env.get("PATH", "").split(os.pathsep):
        env["PATH"] = scripts + os.pathsep + env.get("PATH", "")
    if os.environ.get("SDLC_RUN_AUTH") == "login":
        env.pop("ANTHROPIC_API_KEY", None)
    return env


_HINTS = (
    ("invalid api key", "Claude Code rejected the API key in ANTHROPIC_API_KEY. Fix or remove that key in the shell "
                        "that started the dashboard, or restart it with `SDLC_RUN_AUTH=login sdlc dashboard` to use "
                        "your claude.ai login instead."),
    ("not logged in", "Claude Code is not signed in: use “Sign in again”, or run `claude` in a terminal and /login."),
    ("failed to authenticate", "Claude Code's sign-in has expired: use “Sign in again”, then run the agents again."),
    ("oauth", "Claude Code's sign-in has expired: use “Sign in again”, then run the agents again."),
    ("credit balance", "The Anthropic account has no credit left."),
    ("rate limit", "Claude Code hit a rate or usage limit; try again later."),
    ("unknown command", "Claude Code could not find /sdlc-run: the Agentic SDLC plugin did not load (check SDLC_PLUGIN_DIR)."),
)


def failure_reason(log: Path) -> str | None:
    """A short, actionable reason from the run's log (the CLI's error result, or the last stderr line)."""
    try:
        lines = log.read_text(errors="replace").splitlines()
    except OSError:
        return None
    said = ""
    for line in reversed(lines):
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("type") == "result" and msg.get("is_error"):
            said = str(msg.get("result") or msg.get("subtype") or "")
            break
    if not said:
        said = next((ln for ln in reversed(lines) if ln.strip() and not ln.startswith("{")), "")
    low = said.lower()
    return next((hint for key, hint in _HINTS if key in low), said[:300] or None)


def session_of(log: Path) -> str | None:
    """The Claude Code session id from the run's first `init` message."""
    try:
        with open(log, errors="replace") as fh:
            for line in fh:
                if '"subtype":"init"' in line.replace(" ", ""):
                    return json.loads(line).get("session_id")
    except (OSError, json.JSONDecodeError):
        return None
    return None


def final_words(log: Path) -> str | None:
    """The run's final result: what it did and where it stopped."""
    try:
        lines = log.read_text(errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if '"type":"result"' in line.replace(" ", ""):
            try:
                text = str(json.loads(line).get("result") or "").strip()
            except json.JSONDecodeError:
                return None
            text = text.replace("**", "").replace("`", "")  # the card scrolls, so keep the whole message
            return text[:2000] + ("…" if len(text) > 2000 else "") or None
    return None


def reported_cost(log: Path) -> float | None:
    """The CLI's own total_cost_usd from the run's final `result` message, if it printed one."""
    try:
        lines = log.read_text(errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if '"type":"result"' in line.replace(" ", ""):
            try:
                c = json.loads(line).get("total_cost_usd")
                return float(c) if isinstance(c, (int, float)) else None
            except json.JSONDecodeError:
                return None
    return None


def readable(line: str) -> str:
    """One stream-json message from `claude -p --output-format stream-json` as a short text line."""
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        return line
    kind = msg.get("type")
    if kind == "system" and msg.get("subtype") == "init":
        return f"· session started ({msg.get('model', '')})"
    if kind == "assistant":
        out = []
        for block in msg.get("message", {}).get("content", []):
            if block.get("type") == "text" and block["text"].strip():
                out.append(block["text"].strip())
            elif block.get("type") == "tool_use":
                inp = block.get("input", {})
                arg = inp.get("description") or inp.get("command") or inp.get("file_path") or inp.get("pattern") or ""
                out.append(f"→ {block['name']}: {str(arg)[:160]}")
        prefix = "  " if msg.get("parent_tool_use_id") else ""  # inside a subagent
        return "\n".join(prefix + o for o in out)
    if kind == "result":
        cost = msg.get("total_cost_usd")
        tail = f" · ${cost:.2f}" if isinstance(cost, (int, float)) else ""
        return f"\n✔ done in {round(msg.get('duration_ms', 0) / 1000)}s{tail}\n{msg.get('result', '')}"
    return ""


def _claude_env() -> dict[str, str]:
    env = {**os.environ}
    if os.environ.get("SDLC_RUN_AUTH") == "login":
        env.pop("ANTHROPIC_API_KEY", None)
    return env


def auth_status() -> dict[str, Any]:
    """Who Claude Code is signed in as (`claude auth status`), for the dashboard's sign-in help."""
    binary = os.environ.get("SDLC_CLAUDE_BIN", "claude")
    try:
        r = subprocess.run([binary, "auth", "status", "--json"], capture_output=True, text=True, timeout=20,
                           env=_claude_env(), stdin=subprocess.DEVNULL)
        d = json.loads(r.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return {"logged_in": False, "detail": "Claude Code did not answer"}
    return {"logged_in": bool(d.get("loggedIn")), "method": d.get("authMethod"), "email": d.get("email")}


_login: subprocess.Popen | None = None


def start_login() -> dict[str, Any]:
    """Start `claude auth login`: it opens the claude.ai sign-in page in the browser and finishes by itself."""
    global _login
    if _login and _login.poll() is None:
        return {"started": True, "already": True}
    binary = os.environ.get("SDLC_CLAUDE_BIN", "claude")
    try:
        _login = subprocess.Popen([binary, "auth", "login", "--claudeai"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_claude_env(),
                                  start_new_session=True)
    except OSError as e:
        raise RuntimeError(f"Could not start Claude Code sign-in: {e}") from e
    return {"started": True}
