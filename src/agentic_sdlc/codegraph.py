"""Potpie, the code/context graph the agents read: its health and size for the dashboard, and the explorer link."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


def _potpie(root: Path, *args: str, timeout: float = 30, env: dict[str, str] | None = None) -> dict[str, Any]:
    exe = shutil.which("potpie")
    if not exe:
        raise RuntimeError("Potpie is not installed or not on PATH for the dashboard (run setup-potpie.ps1)")
    if env is not None and Path(exe).suffix.lower() in (".bat", ".cmd", ".ps1"):
        raise RuntimeError("Potpie requires a native executable for isolated calls")
    r = subprocess.run([exe, "--json", *args], cwd=root, capture_output=True, text=True, timeout=timeout,
                       env=env if env is not None else {**os.environ, "PYTHONUTF8": "1", "NO_COLOR": "1"},
                       stdin=subprocess.DEVNULL)
    if env is not None and r.returncode:
        raise RuntimeError("Potpie lookup failed")
    text = (r.stdout or "").strip()
    try:
        return json.loads(text[text.index("{"):]) if "{" in text else {}
    except ValueError:
        raise RuntimeError((r.stderr or text or f"potpie {' '.join(args)} failed").strip()[-300:])


def status(root: Path) -> dict[str, Any]:
    """What Potpie says about this repo's pot, plus how often the agents asked it for context."""
    from . import events

    try:
        s = _potpie(root, "status")
        err = None if s.get("daemon_up") is not None else (s.get("message") or "no answer")
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
        s, err = {}, str(e)
    dp = s.get("data_plane") or {}
    q = dp.get("quality") or {}
    uses = lookups_from_logs(root)
    return {
        "ok": bool(s.get("daemon_up") and s.get("backend_ready")), "error": err,
        "daemon_up": s.get("daemon_up"), "backend": dp.get("backend_profile"), "backend_ready": s.get("backend_ready"),
        "pot": s.get("active_pot"), "sources": (s.get("pot_summary") or {}).get("sources", []),
        "counts": dp.get("counts") or {}, "freshness": dp.get("freshness") or {},
        "quality": {"status": q.get("status"), "open_conflicts": q.get("open_conflicts"),
                    "open_findings": q.get("open_findings"), "counts": q.get("quality_counts") or {}},
        "views": dp.get("reader_backed_includes") or [],
        "skills_missing": (s.get("skills") or {}).get("missing") or [],
        "next": s.get("recommended_next_action"),
        "agent_lookups": len(uses),
        "recent_lookups": [{"run": u["run"], "command": u["command"]} for u in uses[-8:]][::-1],
        "update": update_state(root),
    }


def explorer_url(root: Path) -> str:
    """Start (if needed) Potpie's graph explorer, served by its local daemon, and return its address."""
    d = _potpie(root, "ui", "--no-open")
    if not d.get("url"):
        raise RuntimeError(d.get("message") or "Potpie did not return the explorer address")
    return d["url"]


# ---- Keeping the graph up to date: after a run, record what was built on the work-item branch ----

import re as _re
import threading as _threading

_lock = _threading.Lock()
_IGNORED = (".sdlc/", ".claude/")


def _state_file(root: Path) -> Path:
    return root / ".sdlc" / "run" / "codegraph.json"


def update_state(root: Path) -> dict[str, Any]:
    try:
        return json.loads(_state_file(root).read_text())
    except (OSError, ValueError):
        return {}


def _save(root: Path, **kv: Any) -> None:
    p = _state_file(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({**update_state(root), **kv}, indent=1))


def enabled(cfg: dict[str, Any]) -> bool:
    g = (cfg.get("integrations") or {}).get("code_graph") or {}
    return g.get("tool") == "potpie" and g.get("auto_update", True) is not False


def _git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def pending_changes(root: Path, req: str) -> dict[str, Any]:
    """What the graph has not seen yet on sdlc/<REQ>: from the last recorded commit (or where the branch left
    main) to the branch tip, ignoring the SDLC's own bookkeeping files."""
    head = _git(root, "rev-parse", f"sdlc/{req}")
    if not head:
        return {"head": "", "since": "", "files": []}
    since = (update_state(root).get("branches") or {}).get(req, "")
    if not since or subprocess.run(["git", "merge-base", "--is-ancestor", since, head], cwd=root,
                                   capture_output=True).returncode != 0:  # first time, or history was rewritten
        since = _git(root, "merge-base", head, "main") or _git(root, "merge-base", head, "master")
    files = [f for f in _git(root, "diff", "--name-only", f"{since}..{head}").splitlines()
             if f and not f.startswith(_IGNORED)] if since else []
    return {"head": head, "since": since, "files": files}


def update_from_branch(root: Path, req: str, env: dict[str, str] | None = None, by: str = "auto") -> dict[str, Any]:
    """Run a short headless Claude Code job that reads the branch's new changes and records durable facts in
    Potpie (services, endpoints, datastores, config, decisions, conventions) through verified graph commits.
    It only reads the repository and writes to the graph."""
    from . import events

    if not _lock.acquire(blocking=False):
        return {"status": "busy"}
    try:
        ch = pending_changes(root, req)
        if not ch["head"] or not ch["files"]:
            if ch["head"]:
                _save(root, branches={**(update_state(root).get("branches") or {}), req: ch["head"]})
            return {"status": "up_to_date"}
        files = ch["files"]
        events.emit(root, "codegraph_update_started", req=req, by=by,
                    detail=f"{len(files)} changed files since {ch['since'][:7]}")
        _save(root, running={"req": req, "since": ch["since"], "head": ch["head"], "started": events.now()})
        shown = "\n".join(f"- {f}" for f in files[:150]) + ("\n- …" if len(files) > 150 else "")
        prompt = (
            f"Update the Potpie project-memory graph (pot from this repo) with what was built on branch sdlc/{req} "
            f"between commits {ch['since'][:12]} and {ch['head'][:12]}. Load the potpie-graph and potpie-source-ingestion "
            "skills first and follow them.\n\nChanged files:\n" + shown + "\n\n"
            f"Steps: read `git log --oneline {ch['since'][:12]}..{ch['head'][:12]}` and the diffs or files that matter; "
            "find existing entities with `potpie graph search-entities` before adding anything; then write durable facts "
            "with `potpie graph propose` and `potpie graph commit --verify`: new or changed services and modules, API "
            "endpoints and contracts, datastores, configuration and deployment facts, design decisions and ADRs, and "
            "coding or testing conventions. Cite files and commits as evidence. Skip anything temporary or unverified. "
            "Never record secrets, passwords, tokens or personal data. Do not change any repository file. "
            "End with one line: CODEGRAPH: <n> entities and <m> facts added or updated."
        )
        tools = ["Read", "Grep", "Glob", "Skill", "Bash(potpie:*)", "Bash(git log:*)", "Bash(git diff:*)", "Bash(git show:*)"]
        if os.name == "nt":
            tools += [f"PowerShell({t[5:]}" for t in tools if t.startswith("Bash(")]
        cmd = [os.environ.get("SDLC_CLAUDE_BIN", "claude"), "-p", prompt, "--output-format", "json",
               "--model", os.environ.get("SDLC_CODEGRAPH_MODEL") or "sonnet",
               "--permission-mode", "default", "--allowedTools", *tools]
        try:
            r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=1800,
                               env=env or os.environ.copy(), stdin=subprocess.DEVNULL)
            out = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
        except (OSError, subprocess.TimeoutExpired) as e:
            out, r = {"is_error": True, "result": str(e)}, None
        text = str(out.get("result") or (r.stderr if r else "") or "")
        if out.get("is_error") or not out:
            _save(root, running=None, last={"req": req, "ok": False, "at": events.now(), "error": text[-300:]})
            events.emit(root, "codegraph_update_failed", req=req, by=by, detail=text[-300:])
            return {"status": "failed", "error": text[-300:]}
        m = _re.search(r"CODEGRAPH:\s*(.+)", text)
        summary = (m.group(1) if m else text.strip().splitlines()[-1] if text.strip() else "done")[:200]
        _save(root, running=None, branches={**(update_state(root).get("branches") or {}), req: ch["head"]},
              last={"req": req, "ok": True, "at": events.now(), "summary": summary, "files": len(files),
                    "since": ch["since"][:7], "head": ch["head"][:7], "cost_usd": out.get("total_cost_usd")})
        events.emit(root, "codegraph_updated", req=req, by=by, detail=f"{summary} ({len(files)} files, "
                    f"{ch['since'][:7]}..{ch['head'][:7]})", cost_usd=out.get("total_cost_usd"))
        return {"status": "updated", "summary": summary}
    finally:
        _lock.release()


def lookups_from_logs(root: Path) -> list[dict[str, Any]]:
    """Agents' potpie commands, read from the run logs (coders work in their own checkouts, so their tool calls
    do not all reach the activity log)."""
    out = []
    logs = root / ".sdlc" / "run" / "logs"
    for f in sorted(logs.glob("*.log")) if logs.exists() else []:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in _re.finditer(r'"name":"(?:Bash|PowerShell)","input":\{"command":"(potpie (?:[^"\\]|\\.)*)"', text):
            cmd = m.group(1).encode().decode("unicode_escape", errors="replace")
            out.append({"run": f.stem, "command": cmd[:200]})
    return out


# ---- The graph itself, for the dashboard's picture: read straight from Potpie's Neo4j store ----

def _neo4j(statement: str, params: dict[str, Any] | None = None) -> list[list[Any]]:
    import base64
    import urllib.request
    from urllib.parse import urlparse

    user = os.environ.get("CONTEXT_ENGINE_NEO4J_USERNAME") or os.environ.get("NEO4J_USERNAME") or "neo4j"
    pw = os.environ.get("CONTEXT_ENGINE_NEO4J_PASSWORD") or os.environ.get("NEO4J_PASSWORD")
    if not pw:
        raise RuntimeError("The dashboard has no Neo4j password (add it under Settings > Connectors > Potpie)")
    http = os.environ.get("CONTEXT_ENGINE_NEO4J_HTTP_URL")
    if not http:
        host = urlparse(os.environ.get("CONTEXT_ENGINE_NEO4J_URI") or "bolt://127.0.0.1:7687").hostname or "127.0.0.1"
        http = f"http://{host}:7474"
    body = json.dumps({"statements": [{"statement": statement, "parameters": params or {}}]}).encode()
    rq = urllib.request.Request(f"{http.rstrip('/')}/db/neo4j/tx/commit", data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()})
    try:
        with urllib.request.urlopen(rq, timeout=15) as r:
            d = json.loads(r.read())
    except OSError as e:
        raise RuntimeError(f"Could not reach Neo4j at {http}: {e}") from e
    if d.get("errors"):
        raise RuntimeError(d["errors"][0].get("message", "Neo4j query failed")[:300])
    return [row["row"] for row in d["results"][0]["data"]]


def graph_data(limit: int = 600) -> dict[str, Any]:
    """Things (Potpie entities) and the current facts linking them, for drawing."""
    links = _neo4j(
        "MATCH (a:Entity)-[r:RELATES_TO]->(b:Entity) WHERE r.invalid_at IS NULL "
        "RETURN a.uuid, b.uuid, r.name, r.fact, r.created_at ORDER BY r.created_at DESC LIMIT $limit", {"limit": limit})
    nodes = _neo4j(
        "MATCH (n:Entity) RETURN n.uuid, n.name, [l IN labels(n) WHERE l <> 'Entity'], "
        "coalesce(n.summary, n.description, ''), n.created_at")
    return {
        "nodes": [{"id": u, "name": name or "?", "kind": (kinds or ["Thing"])[0], "summary": (summ or "")[:600],
                   "created": created} for u, name, kinds, summ, created in nodes],
        "links": [{"source": a, "target": b, "name": n or "", "fact": (f or "")[:400], "created": c}
                  for a, b, n, f, c in links],
    }
