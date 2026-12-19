"""Dashboard API: reads .sdlc/ in one repo, streams events live, and records human gate decisions.

Run with `sdlc dashboard`. Binds to localhost only: approving a gate from the UI is a human action.
"""

import asyncio
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool

from .. import (assistant, autonomous, blockers, config, events, generate, gitops, human, questions, release, repo, settings,
               standards, state, usage)
from ..cli import _who, new_work, run_human
from ..cli import defect as defect_item
from ..stages import STAGES, WORK_TYPES
from ..paths import plugin_dir
from .auth import COOKIE, REMEMBER_SECONDS, Auth, AuthError
from .runner import Runner, auth_status, start_login
from . import evidence, factory

STATIC = Path(__file__).parent / "static"
READABLE = {".md", ".json", ".yaml", ".yml", ".txt", ".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs",
            ".java", ".kt", ".rb", ".sql", ".toml", ".css", ".html", ".sh"}
MAX_FILE = 512 * 1024


class FactoryQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=600)
    use_provider: StrictBool = False


class PinChoice(BaseModel):
    choice: str | None
    digest: str | None = None


class StoryImport(BaseModel):
    key: str
    revision: str
    run: StrictBool


class Decision(BaseModel):
    by: str | None = None
    comment: str = ""


class RepoChoice(BaseModel):
    auto_pr: bool | None = None
    auto_merge: bool | None = None
    remote: str | None = None   # an existing git remote of this folder
    url: str | None = None      # or a git URL, added as a remote
    name: str | None = None     # optional name for that new remote
    auto_push: bool | None = None


class DefectDecision(BaseModel):
    action: str  # defer | accept | reopen
    by: str | None = None
    comment: str = ""


class Ask(BaseModel):
    text: str


class NewWork(BaseModel):
    text: str
    title: str
    type: str
    links: list[dict[str, str]] = []
    run: bool = True
    by: str | None = None
    parallel_coders: int | None = None


class LibUpload(BaseModel):
    content: str
    filename: str = ""


class LibNew(BaseModel):
    name: str
    title: str = ""
    agents: list[str] | Literal["all"] = []
    skill: bool = False
    content: str
    filename: str = ""


class Settings(BaseModel):
    documents_format: str | None = None
    models: dict[str, Any] | None = None


class ConnectorValues(BaseModel):
    values: dict[str, str] = {}
    clear: list[str] = []


class Parallel(BaseModel):
    parallel_coders: int | None = None


class SpecValues(BaseModel):
    values: dict[str, str]


class CommitSetup(BaseModel):
    files: list[str]
    message: str
    target: str


class Answer(BaseModel):
    accepted: bool
    note: str = ""


class Answers(BaseModel):
    answers: dict[str, str]


class Retype(BaseModel):
    type: str
    by: str | None = None
    comment: str = ""


def _ts(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


def live_agents(evs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Subagents that started and have not stopped, with their latest action."""
    agents: dict[str, dict[str, Any]] = {}
    for e in evs:
        if e["event"] == "run_finished" and e.get("req"):
            # a run that ended (finished, failed, stopped or paused) leaves none of its sub-agents working
            agents = {k: a for k, a in agents.items() if a.get("req") != e["req"]}
            continue
        aid = e.get("agent_id")
        if not aid:
            continue
        if e["event"] == "agent_start":
            agents[aid] = {"agent_id": aid, "agent": e.get("agent"), "req": e.get("req"), "task": e.get("task"),
                           "started": e["ts"], "last": None, "last_ts": e["ts"], "actions": 0}
        elif aid in agents:
            if e["event"] == "agent_stop":
                del agents[aid]
            elif e["event"] == "tool_use":
                a = agents[aid]
                a.update(last=f"{e.get('tool', '')}: {e.get('detail', '')}", last_ts=e["ts"], actions=a["actions"] + 1)
    return sorted(agents.values(), key=lambda a: a["started"])


def metrics(items: list[dict[str, Any]], evs: list[dict[str, Any]]) -> dict[str, Any]:
    per_stage: dict[str, list[float]] = {s.name: [] for s in STAGES}
    waits: list[float] = []
    for it in items:
        for name, st in it["stages"].items():
            start, end = _ts(st.get("started")), _ts(st.get("ended"))
            if start and end:
                per_stage[name].append((end - start).total_seconds() / 60)
            if st.get("awaiting_since") and st.get("decision"):
                waits.append((_ts(st["decision"]["at"]) - _ts(st["awaiting_since"])).total_seconds() / 60)
    approvals = sum(e["event"] == "gate_approved" for e in evs)
    rejections = sum(e["event"] == "gate_rejected" for e in evs)
    tasks = [t for it in items for t in it["tasks"]]
    avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None  # noqa: E731
    by_type = []
    for name, w in WORK_TYPES.items():
        mine = [i for i in items if state.item_type(i) == name]
        cycle = [(_ts(i["updated"]) - _ts(i["created"])).total_seconds() / 3600 for i in mine if i["status"] == "done"]
        by_type.append({"type": name, "title": w.title, "total": len(mine),
                        "open": sum(i["status"] != "done" for i in mine),
                        "done": len(cycle), "avg_cycle_h": avg(cycle)})
    return {
        "items": {"total": len(items), "active": sum(i["status"] == "active" for i in items),
                  "blocked": sum(i["status"] == "blocked" for i in items),
                  "done": sum(i["status"] == "done" for i in items)},
        "gates": {"approved": approvals, "rejected": rejections,
                  "rework_rate": round(rejections / (approvals + rejections), 2) if approvals + rejections else None,
                  "avg_wait_min": avg(waits)},
        "tasks": {"total": len(tasks), "done": sum(t["status"] == "done" for t in tasks),
                  "first_try": sum(t["status"] == "done" and t["attempts"] == 1 for t in tasks),
                  "blocked": sum(t["status"] == "blocked" for t in tasks)},
        "agents": {"runs": sum(e["event"] == "agent_start" for e in evs),
                   "tool_calls": sum(e["event"] == "tool_use" for e in evs)},
        "by_type": by_type,
        "stage_minutes": [{"stage": s.name, "title": s.title, "avg": avg(per_stage[s.name]),
                           "count": len(per_stage[s.name])} for s in STAGES],
    }


def create_app(root: Path) -> FastAPI:
    app = FastAPI(title="AI-SDLC dashboard")
    signin = Auth()
    app.state.auth = signin
    OPEN = {"/api/mode", "/api/auth/status", "/api/auth/login", "/api/auth/setup", "/api/auth/logout"}

    @app.middleware("http")
    async def require_signin(request: Request, call_next):
        """Every API call needs a signed-in browser session; the page and its assets stay public so the
        login screen can load."""
        path = request.url.path
        if path.startswith("/api/") and path not in OPEN and not signin.user(request.cookies.get(COOKIE)):
            return JSONResponse({"detail": "Sign in to use the dashboard", "signin": True}, status_code=401)
        return await call_next(request)

    class Credentials(BaseModel):
        username: str
        password: str
        remember: bool = False

    def _session(resp: JSONResponse, token: str, remember: bool = False) -> JSONResponse:
        # without "remember me" the cookie has no lifetime, so it ends when the browser closes
        resp.set_cookie(COOKIE, token, max_age=REMEMBER_SECONDS if remember else None, httponly=True,
                        samesite="strict", path="/")
        return resp

    @app.get("/api/auth/status")
    def auth_state(request: Request) -> dict[str, Any]:
        return {"user": signin.user(request.cookies.get(COOKIE)), "setup_needed": signin.setup_needed()}

    @app.post("/api/auth/setup")
    def auth_setup(body: Credentials, request: Request) -> JSONResponse:
        """First visit only: create the first account and sign in."""
        person(request)
        try:
            signin.create(body.username, body.password, first_only=True)
            token = signin.login(body.username, body.password, body.remember)
        except AuthError as e:
            raise HTTPException(e.status, str(e)) from e
        events.emit(root, "dashboard_account_created", by=body.username.strip(), detail="first account")
        return _session(JSONResponse({"user": signin.user(token)}), token, body.remember)

    @app.post("/api/auth/login")
    def auth_login(body: Credentials, request: Request) -> JSONResponse:
        person(request)
        try:
            token = signin.login(body.username, body.password, body.remember)
        except AuthError as e:
            raise HTTPException(e.status, str(e)) from e
        return _session(JSONResponse({"user": signin.user(token)}), token, body.remember)

    @app.post("/api/auth/logout")
    def auth_logout(request: Request) -> JSONResponse:
        signin.logout(request.cookies.get(COOKIE))
        resp = JSONResponse({"user": None})
        resp.delete_cookie(COOKIE, path="/")
        return resp

    def cfg() -> dict[str, Any]:
        return config.load(root)

    runner = Runner(root, cfg)
    app.state.runner = runner

    from .. import jira

    def person(request: Request) -> None:
        """Human actions need the dashboard's per-launch token and a same-origin browser request."""
        if not human.from_browser({k.lower(): v for k, v in request.headers.items()}):
            raise HTTPException(403, "This is a human decision: use the dashboard page in your browser, "
                                     "or `sdlc ...` in a terminal.")

    def jira_autostart(req: str) -> None:
        try:
            runner.start(req)
        except RuntimeError as e:
            events.emit(root, "jira_autostart_failed", req=req, source="jira", detail=str(e)[:300])

    app.state.jira_poller = jira.start_poller(root, cfg, jira_autostart)

    @app.get("/api/jira")
    def jira_status() -> dict[str, Any]:
        """Jira intake: settings (no secrets), credentials present or not, imported keys, last poll."""
        return jira.status(root, cfg())

    @app.post("/api/jira/sync", dependencies=[Depends(person)])
    def jira_sync(dry_run: bool = False) -> dict[str, Any]:
        """Pull new stories now instead of waiting for the next poll."""
        if not jira.enabled(cfg()):
            raise HTTPException(409, "Jira intake is off: set integrations.tracker: jira in sdlc.config.yaml")
        try:
            result = jira.sync(root, cfg(), dry_run=dry_run)
        except jira.JiraError as e:
            jira.record(root, None, str(e))
            raise HTTPException(502, str(e)) from e
        if not dry_run:
            jira.record(root, result, None)
        return result

    def guard(fn, *args):
        try:
            return fn(*args)
        except (state.StateError, release.ReleaseError, gitops.GitError) as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/api/mode")
    def mode() -> dict[str, Any]:
        return {"mode": "project"}

    @app.get("/api/project")
    def project() -> dict[str, Any]:
        c = cfg()
        return {"root": str(root), "project": c["project"], "stack": c["stack"],
                "stages": [{"name": s.name, "title": s.title, "purpose": s.purpose, "automated": s.automated,
                            "agents": [st.agent for st in s.steps], **c["stages"].get(s.name, {})} for s in STAGES],
                "work_types": [{k: v for k, v in config.work_type(c, n).items() if k != "steps"}
                               | {"agents": {st: [a.agent for a in steps] for st, steps in WORK_TYPES[n].steps.items()}}
                               for n in WORK_TYPES]}

    def running() -> set[str]:
        """Items with agents at work: started from the dashboard, or seen working through the hooks (e.g. a run
        started in a terminal), so their tasks are not mistaken for abandoned ones."""
        return ({r["req"] for r in runner.list() if r["status"] == "running"}
                | {a["req"] for a in live_agents(events.read(root)) if a.get("req")})

    def intake_config() -> dict[str, Any]:
        c = cfg()
        if not jira.enabled(c):
            raise HTTPException(409, "Jira intake is off. Set integrations.tracker to jira.")
        return c

    @app.get("/api/jira/inbox")
    def jira_inbox(reference: str = Query("", max_length=1024)) -> dict[str, Any]:
        try:
            return jira.inbox(root, intake_config(), reference)
        except (jira.JiraError, TimeoutError) as e:
            raise HTTPException(502, str(e) if isinstance(e, jira.JiraError) and not e.__cause__
                                else "Jira lookup failed. Check the connector and configured query.") from e

    @app.post("/api/jira/import", dependencies=[Depends(person)])
    def import_story(body: StoryImport) -> dict[str, Any]:
        c = intake_config()
        try:
            result = jira.sync(root, c, selected=body.key, revision=body.revision)
        except (jira.JiraError, TimeoutError) as e:
            raise HTTPException(409, str(e) if isinstance(e, jira.JiraError) and not e.__cause__
                                else "Jira could not confirm the story. Refresh and retry.") from e
        if "existing" in result:
            return {"req": result["existing"], "existing": True}
        if result["failed"]:
            raise HTTPException(409, result["failed"][0]["error"])
        req = result["imported"][0]["req"]
        if body.run:
            try:
                run_agents(req)
            except HTTPException as e:
                return {"req": req, "run_error": e.detail}
        return {"req": req, "existing": False}

    @app.get("/api/home")
    def home() -> dict[str, Any]:
        """Workspace roles, workflow plans and last unfinished job."""
        c = cfg()
        plugin = plugin_dir()
        return {"user": _who(), "project": c["project"]["name"],
                "team": assistant.team(c, live_agents(events.read(root)), plugin),
                "last_job": assistant.last_job(root, c, running(), {
                    r["req"] for r in runner.list() if r["status"] == "paused"
                    and r["id"] == next(x["id"] for x in runner.list() if x["req"] == r["req"])}),
                "work_types": [{"name": n, "title": config.work_type(c, n)["title"],
                                "purpose": config.work_type(c, n)["purpose"], "plan": assistant.plan(c, n)}
                               for n in WORK_TYPES]}

    @app.get("/api/library")
    def library() -> dict[str, Any]:
        """Standards, skills and templates the agents use: whose each one is and who uses it."""
        c = cfg()
        fmt = generate.doc_format(root)
        return {"standards": standards.resolve(root, c), "templates": standards.templates(root, fmt), "format": fmt,
                "found": [f for f in standards.detect(root)
                          if f["path"] not in {s["path"] for s in standards.resolve(root, c)}],
                "agents": standards.all_agents()}

    def lib(fn, *args):
        try:
            return fn(*args)
        except standards.LibraryError as e:
            raise HTTPException(422, str(e)) from e

    @app.get("/api/library/{kind}/download")
    def lib_download(kind: str, name: str) -> PlainTextResponse:
        entry = lib(standards.locate, root, cfg(), kind, name)
        p = root / entry["path"]
        if not p.is_file():
            raise HTTPException(404, f"{entry['path']} is missing")
        return PlainTextResponse(p.read_text(), media_type="text/markdown",
                                 headers={"Content-Disposition": f'attachment; filename="{p.name}"'})

    def changed(what: str, kind: str, name: str, out: dict[str, Any]) -> dict[str, Any]:
        c = cfg()
        generate.write_claude_md(root, c)  # the standards list in CLAUDE.md follows
        events.emit(root, "library_changed", by=_who(), detail=f"{what} {kind} {name}: {out.get('path', '')}")
        return {"ok": True, **out, "entry": lib(standards.locate, root, c, kind, name) if what != "removed" else None}

    @app.post("/api/library/{kind}/{name:path}/reset", dependencies=[Depends(person)])
    def lib_reset(kind: str, name: str) -> dict[str, Any]:
        """A person puts the default back (the replaced version is kept in .sdlc/library-history/)."""
        return changed("reset", kind, name, lib(standards.reset, root, cfg(), kind, name))

    @app.post("/api/library/similar")
    def lib_similar(n: LibUpload, title: str = "") -> dict[str, Any]:
        """Does this upload look like a standard the project already has? (then replace it, don't add it)"""
        return {"match": standards.similar(root, cfg(), title, n.content)}

    @app.post("/api/library/standard", dependencies=[Depends(person)])
    def lib_add(n: LibNew) -> dict[str, Any]:
        """A person adds the team's own standard or skill and picks the agents that follow it."""
        return changed("added", "standard", n.name,
                       lib(standards.add, root, n.name, n.title, n.agents, n.content, n.skill, n.filename))

    @app.delete("/api/library/standard/{name}", dependencies=[Depends(person)])
    def lib_remove(name: str) -> dict[str, Any]:
        return changed("removed", "standard", name, lib(standards.remove, root, name))

    @app.post("/api/library/{kind}/{name:path}", dependencies=[Depends(person)])
    def lib_replace(kind: str, name: str, u: LibUpload) -> dict[str, Any]:
        """A person uploads a new version of a standard, skill or template."""
        return changed("replaced", kind, name, lib(standards.replace, root, cfg(), kind, name, u.content, u.filename))

    @app.get("/api/codegraph")
    def codegraph_status() -> dict[str, Any]:
        """Potpie, the code graph agents read: health, size, freshness, and the agents' lookups."""
        from .. import codegraph
        return codegraph.status(root)

    @app.get("/api/codegraph/graph")
    def codegraph_graph() -> dict[str, Any]:
        """The graph's things and links, read from Potpie's Neo4j store, for the dashboard's picture."""
        from .. import codegraph
        try:
            return codegraph.graph_data()
        except Exception as e:
            raise HTTPException(503, str(e)) from e

    @app.post("/api/codegraph/update", dependencies=[Depends(person)])
    def codegraph_update(body: dict[str, Any]) -> dict[str, Any]:
        """A person asks to record a work item's built changes in the graph now."""
        from .. import codegraph
        req = str(body.get("req") or "")
        guard(state.load, root, req)
        if not codegraph.enabled(cfg()):
            raise HTTPException(409, "No Potpie code graph is configured (integrations.code_graph.tool: potpie)")
        ch = codegraph.pending_changes(root, req)
        runner.update_code_graph(req, by=_who())
        return {"started": True, "files": len(ch["files"])}

    @app.post("/api/codegraph/explorer", dependencies=[Depends(person)])
    def codegraph_explorer() -> dict[str, Any]:
        from .. import codegraph
        try:
            return {"url": codegraph.explorer_url(root)}
        except Exception as e:
            raise HTTPException(503, str(e)) from e

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        """Document format and the model each agent runs on, with where each was set."""
        return settings.read(root)

    @app.put("/api/settings", dependencies=[Depends(person)])
    def put_settings(s: Settings) -> dict[str, Any]:
        """A person changes the document format or the agents' models (written to sdlc.config.yaml)."""
        try:
            out = settings.save(root, s.documents_format, s.models)
        except settings.SettingsError as e:
            raise HTTPException(422, str(e)) from e
        events.emit(root, "settings_changed", by=_who(),
                    detail=", ".join(k for k, v in (("documents.format", s.documents_format), ("models", s.models))
                                     if v is not None))
        return out

    from .. import connectors

    def connectors_changed(changed: list[str]) -> None:
        if not changed:
            return
        events.emit(root, "connectors_changed", by=_who(), detail=", ".join(changed))  # names only, never values
        if any(connectors.FIELDS[k]["connector"] == "potpie" for k in changed):
            connectors.restart_potpie(root)

    @app.get("/api/connectors")
    def get_connectors() -> list[dict[str, Any]]:
        """Jira, GitHub, agent CLIs and Potpie: what is set and where it comes from. Never a secret's value."""
        try:
            return connectors.read()
        except connectors.ConnectorError as e:
            raise HTTPException(500, str(e)) from e

    @app.put("/api/connectors/{name}", dependencies=[Depends(person)])
    def put_connector(name: str, body: ConnectorValues) -> list[dict[str, Any]]:
        try:
            connectors_changed(connectors.save(name, body.values, body.clear))
            return connectors.read()
        except connectors.ConnectorError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/connectors/import", dependencies=[Depends(person)])
    def import_connectors() -> dict[str, Any]:
        """Move what the env file or environment provides into Settings."""
        try:
            changed = connectors.import_env()
            connectors_changed(changed)
            return {"imported": len(changed), "connectors": connectors.read()}
        except connectors.ConnectorError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/api/connectors/{name}/test", dependencies=[Depends(person)])
    def test_connector(name: str) -> dict[str, Any]:
        try:
            return {"ok": True, "detail": connectors.test(name, root, cfg())}
        except connectors.ConnectorError as e:
            return {"ok": False, "detail": str(e)}

    @app.put("/api/settings/parallel", dependencies=[Depends(person)])
    def put_parallel_default(p: Parallel) -> dict[str, Any]:
        """The project default for coders working on one item at once."""
        try:
            out = settings.save_parallel_coders(root, p.parallel_coders or 0)
        except settings.SettingsError as e:
            raise HTTPException(422, str(e)) from e
        events.emit(root, "settings_changed", by=_who(), detail=f"parallel coders default {p.parallel_coders}")
        return out

    @app.put("/api/items/{req}/parallel", dependencies=[Depends(person)])
    def put_item_parallel(req: str, p: Parallel) -> dict[str, Any]:
        """This item's coder limit, or null to follow the project default. Applies from the next task started."""
        guard(state.set_parallel_coders, root, req, p.parallel_coders)
        cap = state.coder_cap(state.load(root, req), cfg())
        events.emit(root, "parallel_coders_set", req=req, by=_who(),
                    detail=f"{cap} at once" + ("" if p.parallel_coders else " (project default)"))
        return {"parallel_coders": p.parallel_coders, "effective": cap}

    @app.post("/api/home/classify")
    def classify(a: Ask) -> dict[str, Any]:
        if not a.text.strip():
            raise HTTPException(422, "Tell me what you need")
        return assistant.classify(a.text, state.load_all(root), cfg())

    @app.post("/api/home/start", dependencies=[Depends(person)])
    def start_work(w: NewWork) -> dict[str, Any]:
        """A person confirms the suggested work item: it is created and, if asked, the agents start on it."""
        if w.type not in WORK_TYPES:
            raise HTTPException(422, f"type must be one of {', '.join(WORK_TYPES)}")
        if not w.title.strip():
            raise HTTPException(422, "Give the work a title")
        if any(x.get("rel") not in ("updates", "fixes", "blocked_by") or not x.get("req") for x in w.links):
            raise HTTPException(422, "links: rel updates, fixes or blocked_by, and a req")
        if w.parallel_coders is not None and not 1 <= w.parallel_coders <= state.MAX_PARALLEL_CODERS:
            raise HTTPException(422, f"parallel coders must be 1 to {state.MAX_PARALLEL_CODERS}")
        made = guard(new_work, root, cfg(), w.title.strip(), w.type, w.links, w.text, w.by or _who())
        if w.parallel_coders is not None:
            guard(state.set_parallel_coders, root, made["req"], w.parallel_coders)
        events.emit(root, "item_requested", req=made["req"], by=w.by or _who(), detail=f"{w.type} from the dashboard: {w.title}")
        run = None
        held = blockers.blocking(guard(blockers.find, root, cfg(), made["req"]))
        if w.run and held:  # don't start a run that would stop at once: the person sees the checklist instead
            return {**made, "run": None, "blockers": held}
        if w.run:
            try:
                run = runner.start(made["req"]).public()
            except RuntimeError as e:
                return {**made, "run": None, "run_error": str(e)}
        return {**made, "run": run}

    @app.get("/api/items")
    def items() -> list[dict[str, Any]]:
        return state.load_all(root)

    @app.get("/api/effort")
    def get_effort() -> dict[str, Any]:
        """Per item: what the agents cost (USD, working hours) and the estimated hours for a person."""
        from .. import effort
        active = {r["req"] for r in runner.list() if r["status"] == "running"}
        return effort.summarize(root, state.load_all(root), events.read(root), cfg(), active, events.now())

    @app.get("/api/items/{req}")
    def item(req: str) -> dict[str, Any]:
        it = guard(state.load, root, req)
        reviews = {}
        for t in it["tasks"]:
            p = root / ".sdlc" / "reviews" / f"{req}-{t['id']}.md"
            if p.exists():
                first = p.read_text().splitlines()[:1]
                reviews[t["id"]] = first[0].removeprefix("Verdict:").strip() if first else ""
        run = runner.active(req)
        last = next((r for r in runner.list() if r["req"] == req), None)  # newest first
        latest = last  # for "View last run log", whatever stage it was in
        cur_start = (it["stages"].get(it["current_stage"] or "", {}) or {}).get("started") or ""
        if last and (not cur_start or last["started"] < cur_start):
            last = None  # that run was for an earlier stage: don't show it as this stage's
        c = cfg()
        wt = config.work_type(c, state.item_type(it))
        return {**it, "type": wt["name"], "reviews": reviews, "pr": it.get("pr"), "deployments": it.get("deployments", []),
                "loop": autonomous.dashboard_summary(root, c, it),
                "smoke": it.get("smoke", []), "next": state.next_action(root, c, req),
                "run": run.public() if run else None, "stage_titles": wt["stage_titles"],
                "can_retype": it["stages"]["development"]["status"] in (state.PENDING, state.SKIPPED),
                "flow": assistant.item_flow(root, c, it, events.read(root)), "user": _who(),
                "last_run": last if last and last["status"] != "running" else None,
                "latest_run": latest,
                "blockers": guard(blockers.find, root, c, req, req in running()),
                "agents_active": req in running(),
                "paused": assistant.pause_info(events.read(root), latest)
                if latest and latest["status"] == "paused" and not run else None,
                "go_live": release.go_live(c, it, root),
                "git": repo.branch_status(root, c, req), "auto_push": repo.auto_push(c), "auto_merge": repo.auto_merge(c),
                "coders": {"effective": state.coder_cap(it, c), "own": it.get("parallel_coders"),
                           "default": c["stages"]["development"].get("parallel_coders", 1),
                           "max": state.MAX_PARALLEL_CODERS},
                "doc_format": generate.doc_format(root, req), "doc_format_own": it.get("format") in generate.FORMATS}

    def scoped_item(req: str) -> dict:
        if not re.fullmatch(r"REQ-[0-9]{1,12}", req):
            raise HTTPException(404, "Unknown work item")
        it = guard(state.load, root, req)
        if it["id"] != req:
            raise HTTPException(409, "Work item identity mismatch")
        return it

    @app.get("/api/factory")
    def factory_mode() -> dict:
        return {"provider": factory.provider()}

    @app.post("/api/items/{req}/ask", dependencies=[Depends(person)])
    def ask_factory(req: str, body: FactoryQuestion) -> dict:
        it = scoped_item(req)
        if not body.question.strip():
            raise HTTPException(422, "Enter a work-item question.")
        last = next((r["status"] for r in runner.list() if r["req"] == req), None)
        try:
            return guard(factory.answer, root, cfg(), it, events.read(root, req=req), req in running(), last,
                         body.question.strip(), body.use_provider)
        except ValueError as e:
            raise HTTPException(409, "Provider disabled or invalid input. Remove sensitive values and try locally.") from e

    @app.get("/api/items/{req}/context")
    def context_preview(req: str) -> dict:
        return evidence.inspect(root, cfg(), scoped_item(req), events.read(root, req=req))

    @app.post("/api/items/{req}/context", dependencies=[Depends(person)])
    def context_preference(req: str, body: PinChoice) -> dict:
        it = scoped_item(req)
        if req in running() or any(t["status"] in ("running", "in_review") for t in it["tasks"]):
            raise HTTPException(409, "Wait for active work to stop before changing context.")
        if body.choice is not None and (it["status"] == "done" or it["stages"]["development"]["status"]
                                        not in ("pending", "in_progress", "blocked")):
            raise HTTPException(409, "Development is not accepting optional inputs.")
        try:
            autonomous.save_context_pin(root, cfg(), it, body.choice, body.digest)
        except (autonomous.Pause, OSError, UnicodeError) as e:
            raise HTTPException(409, "Reference unavailable or changed. Refresh Context Explorer.") from e
        return {"saved": True}

    @app.get("/api/items/{req}/live")
    def item_live(req: str, stage: str | None = None) -> dict[str, Any]:
        """The control-room view of one stage: orchestrator, lead, sub-agents and their handoffs."""
        it = guard(state.load, root, req)
        return assistant.live_view(root, cfg(), it, events.read(root), stage, req in running())

    @app.get("/api/go-live")
    def ready_to_go_live() -> list[dict[str, Any]]:
        """Items whose Release is approved and that a person still has to take live."""
        c = cfg()
        out = []
        for it in state.load_all(root):
            g = release.go_live(c, it, root)
            if g and g["state"] == "ready":
                out.append({"req": it["id"], "title": it["title"], "type": state.item_type(it), **g})
        return out

    class WentLive(BaseModel):
        version: str = ""
        note: str = ""

    @app.post("/api/items/{req}/went-live", dependencies=[Depends(person)])
    def went_live(req: str, w: WentLive) -> dict[str, Any]:
        """A person records that they deployed the item to production (agents never do this)."""
        it = guard(state.load, root, req)
        g = release.go_live(cfg(), it, root)
        if not g:
            raise HTTPException(409, "Release is not approved yet")
        msg = act("deployed", req, {"env": g["env"], "version": w.version or g["version"] or "", "note": w.note}, None)
        return {"ok": True, "message": msg, "go_live": release.go_live(cfg(), state.load(root, req), root)}

    @app.post("/api/items/{req}/help/explain", dependencies=[Depends(person)])
    async def explain_help(req: str) -> dict[str, Any]:
        """A person asks for plain-language next steps for what the last run asked (a quick AI call)."""
        r = await asyncio.to_thread(guard, blockers.explain_help, root, req)
        events.emit(root, "help_explained", req=req, by=_who(),
                    detail="next steps by AI" + (f" · ${r['cost_usd']:.2f}" if isinstance(r.get("cost_usd"), (int, float)) else ""))
        return r

    @app.post("/api/items/{req}/decision", dependencies=[Depends(person)])
    def decision(req: str, a: Answer) -> dict[str, Any]:
        """A person answers the agents' question (accept, or say what to do instead); it is written to the spec."""
        guard(state.load, root, req)
        return guard(blockers.record_decision, root, req, a.accepted, a.note, _who())

    @app.post("/api/items/{req}/help-handled", dependencies=[Depends(person)])
    def help_handled(req: str) -> dict[str, Any]:
        """A person says the last run's request for help is dealt with (the note goes away)."""
        events.emit(root, "help_handled", req=req, by=_who(), detail="marked as handled")
        return {"ok": True}

    @app.post("/api/items/{req}/fix-commits", dependencies=[Depends(person)])
    def fix_commits(req: str) -> dict[str, Any]:
        if runner.active(req):
            raise HTTPException(409, "Agents are running for this item; stop them first")
        r = guard(blockers.fix_commits, root, req)
        events.emit(root, "commits_fixed", req=req, by=_who(),
                    detail=f"dropped {', '.join(r['dropped']) or 'none'}; reworded {', '.join(r['reworded']) or 'none'}"
                           + (f"; force-pushed (old history in {r['backup']})" if r.get("force_pushed") else ""))
        return r

    @app.post("/api/items/{req}/reset-tasks", dependencies=[Depends(person)])
    def reset_tasks(req: str) -> dict[str, Any]:
        if runner.active(req):
            raise HTTPException(409, "Agents are running for this item; stop them first")
        r = guard(blockers.reset_tasks, root, req)
        events.emit(root, "tasks_reset", req=req, by=_who(), detail=", ".join(r["reset"]) or "none")
        return r

    @app.post("/api/items/{req}/free-worktrees", dependencies=[Depends(person)])
    def free_worktrees(req: str) -> dict[str, Any]:
        if runner.active(req):
            raise HTTPException(409, "Agents are running for this item; stop them first")
        r = guard(blockers.free_worktrees, root, req)
        events.emit(root, "worktrees_freed", req=req, by=_who(), detail=", ".join(r["freed"]) or "none")
        return r

    @app.get("/api/blockers")
    def all_blockers() -> list[dict[str, Any]]:
        """Every open item that needs a person before its agents can start (for "Waiting for you")."""
        return blockers.all_items(root, cfg(), running())

    @app.get("/api/items/{req}/questions")
    def get_questions(req: str) -> dict[str, Any]:
        """The open questions the agents left in the stage's document (spec or design), for the review."""
        return questions.for_item(root, guard(state.load, root, req))

    @app.post("/api/items/{req}/questions", dependencies=[Depends(person)])
    def answer_questions(req: str, a: Answers) -> dict[str, Any]:
        """A person answers open questions; the answers are written into the document the agents read."""
        return guard(questions.answer, root, guard(state.load, root, req), a.answers, _who())

    @app.post("/api/items/{req}/questions/suggest", dependencies=[Depends(person)])
    async def suggest_answers(req: str) -> dict[str, Any]:
        r = await asyncio.to_thread(guard, questions.suggest, root, guard(state.load, root, req))
        events.emit(root, "answers_suggested", req=req, by=_who(),
                    detail="AI draft" + (f" · ${r['cost_usd']:.2f}" if isinstance(r.get("cost_usd"), (int, float)) else ""))
        return r

    @app.get("/api/items/{req}/spec")
    def spec_form(req: str) -> dict[str, Any]:
        return blockers.spec_form(root, guard(state.load, root, req))

    @app.post("/api/items/{req}/spec/suggest", dependencies=[Depends(person)])
    async def suggest_spec(req: str) -> dict[str, Any]:
        """A person asks for an AI draft of the spec sections (one short, read-only Claude Code call)."""
        it = guard(state.load, root, req)
        r = await asyncio.to_thread(guard, blockers.suggest_spec, root, cfg(), it)
        events.emit(root, "spec_suggested", req=req, by=_who(), detail=f"draft by {r['model']}"
                    + (f" · ${r['cost_usd']:.2f}" if isinstance(r.get("cost_usd"), (int, float)) else ""))
        return r

    @app.post("/api/items/{req}/spec", dependencies=[Depends(person)])
    def save_spec(req: str, s: SpecValues) -> dict[str, Any]:
        """A person fills in the spec sections the agents need (a task's What and why, Done when, ...)."""
        it = guard(state.load, root, req)
        p = guard(blockers.write_spec, root, it, s.values)
        events.emit(root, "spec_written", req=req, by=_who(), detail=f"{', '.join(s.values)} in {p.relative_to(root)}")
        return blockers.spec_form(root, state.load(root, req))

    class Switch(BaseModel):
        target: str

    def no_git_while_agents_run() -> None:
        """Agents write into this folder: committing or switching its branch under them moves their work."""
        if busy := sorted(running()):
            raise HTTPException(409, f"Agents are running on {', '.join(busy)}; wait for the run to finish (or stop it) "
                                     "before committing or switching branches.")

    @app.get("/api/repo")
    def repo_info() -> dict[str, Any]:
        """The repository agents push to: this folder's git remotes and the selected one."""
        return repo.info(root, cfg())

    @app.put("/api/repo", dependencies=[Depends(person)])
    def repo_select(ch: RepoChoice) -> dict[str, Any]:
        """A person picks the push target (a remote, or a git URL) and whether branches push when a run ends."""
        try:
            out = repo.select(root, ch.remote, ch.url, ch.name, ch.auto_push, ch.auto_pr, ch.auto_merge)
        except (repo.RepoError, gitops.GitError) as e:
            raise HTTPException(422, str(e)) from e
        events.emit(root, "repo_selected", by=_who(),
                    detail=f"push to {out['remote']} ({out['push_url']}), auto-push {'on' if out['auto_push'] else 'off'}, "
                           f"auto-PR {'on' if out['auto_pr'] else 'off'}, auto-merge {'on' if out['auto_merge'] else 'off'}")
        return out

    @app.get("/api/items/{req}/pr-status")
    def pr_state(req: str) -> dict[str, Any]:
        """The item's PR as GitHub sees it now: open/merged, draft, conflicts."""
        pr = guard(state.load, root, req).get("pr")
        if not pr:
            return {"pr": None}
        try:
            return {"pr": pr, **repo.pr_status(root, pr["number"])}
        except repo.RepoError as e:
            return {"pr": pr, "error": str(e)}

    @app.post("/api/items/{req}/open-pr", dependencies=[Depends(person)])
    def open_pr(req: str) -> dict[str, Any]:
        """Open (or update) the item's pull request now, like `sdlc pr`."""
        guard(state.load, root, req)
        try:
            out = repo.open_pr(root, req)
        except repo.RepoError as e:
            events.emit(root, "pr_failed", req=req, by=_who(), detail=str(e)[:300])
            raise HTTPException(422, str(e)) from e
        return out

    @app.post("/api/items/{req}/merge", dependencies=[Depends(person)])
    def merge(req: str) -> dict[str, Any]:
        """A person merges the item's PR; refused when GitHub reports conflicts."""
        item = guard(state.load, root, req)
        try:
            out = repo.merge_pr(root, req)
        except repo.RepoError as e:
            raise HTTPException(409, str(e)) from e
        state.set_pr(root, req, {**item["pr"], "merged": True})
        events.emit(root, "pr_merged", req=req, by=_who(), detail=f"#{out['number']} merged from the dashboard")
        return out

    @app.post("/api/items/{req}/push", dependencies=[Depends(person)])
    def push_branch(req: str) -> dict[str, Any]:
        """Push the work item's sdlc/<REQ> branch to the selected remote (never a base branch)."""
        guard(state.load, root, req)
        try:
            out = repo.push(root, cfg(), req)
        except gitops.GitError as e:
            events.emit(root, "push_failed", req=req, by=_who(), detail=str(e)[:300])
            raise HTTPException(409, str(e)) from e
        events.emit(root, "branch_pushed", req=req, by=_who(), detail=f"{out['branch']} → {out['remote']} at {out['head']}")
        return {**out, "git": repo.branch_status(root, cfg(), req)}

    @app.post("/api/git/switch", dependencies=[Depends(person)])
    def switch_branch(s: Switch) -> dict[str, Any]:
        no_git_while_agents_run()
        r = guard(blockers.switch, root, s.target)
        events.emit(root, "branch_switched", by=_who(), detail=f"{r['from']} → {r['branch']}")
        return r

    @app.post("/api/git/commit", dependencies=[Depends(person)])
    def commit_setup(cm: CommitSetup) -> dict[str, Any]:
        """A person commits project-setup files, by default to the base branch (this folder then switches to it)."""
        no_git_while_agents_run()
        r = guard(blockers.commit_setup, root, cfg(), cm.files, cm.message, cm.target)
        events.emit(root, "setup_committed", by=_who(), detail=f"{len(r['files'])} files to {r['branch']} at {r['commit']}")
        return r

    @app.get("/api/events")
    def get_events(limit: int = Query(200, le=5000), req: str | None = None) -> list[dict[str, Any]]:
        return events.read(root, limit=limit, req=req)

    @app.get("/api/live")
    def live() -> list[dict[str, Any]]:
        return live_agents(events.read(root))

    @app.get("/api/metrics")
    def get_metrics() -> dict[str, Any]:
        evs = events.read(root)
        return {**metrics(state.load_all(root), evs), "ai": usage.summarize(evs, cfg())}

    @app.get("/api/usage")
    def get_usage(req: str | None = None) -> dict[str, Any]:
        return usage.summarize(events.read(root), cfg(), req)

    @app.get("/api/file")
    def read_file(path: str) -> dict[str, Any]:
        p = (root / path).resolve()
        if not p.is_relative_to(root) or p.suffix not in READABLE or ".git" in p.parts:
            raise HTTPException(403, "Only text files inside the repo can be opened")
        if not p.is_file():
            raise HTTPException(404, f"{path} not found")
        if p.stat().st_size > MAX_FILE:
            raise HTTPException(413, f"{path} is larger than 512 KB")
        return {"path": path, "content": p.read_text(errors="replace")}

    def act(action: str, req: str, args: dict[str, Any], by: str | None) -> str:
        return guard(run_human, root, cfg(), action, req, args, by or _who(), "dashboard")

    @app.post("/api/items/{req}/approve", dependencies=[Depends(person)])
    def approve(req: str, d: Decision) -> dict[str, Any]:
        act("approve", req, {"comment": d.comment}, d.by)
        import threading  # the Release approval may make the PR due for auto-merge; GitHub calls run aside
        threading.Thread(target=runner.auto_merge_if_ready, args=(req,), daemon=True).start()
        return {"ok": True, "next_stage": state.load(root, req)["current_stage"]}

    @app.post("/api/items/{req}/reject", dependencies=[Depends(person)])
    def reject(req: str, d: Decision) -> dict[str, Any]:
        if not d.comment.strip():
            raise HTTPException(422, "Say what the agents should change")
        act("reject", req, {"comment": d.comment}, d.by)
        return {"ok": True}

    @app.post("/api/items/{req}/defects/{did}", dependencies=[Depends(person)])
    def decide_defect(req: str, did: str, d: DefectDecision) -> dict[str, Any]:
        """A person defers, accepts or reopens a defect (agents cannot defer or accept)."""
        if d.action not in ("defer", "accept", "reopen"):
            raise HTTPException(422, "action must be defer, accept or reopen")
        if not d.comment.strip():
            raise HTTPException(422, "Say why")
        if d.action == "reopen":
            return {"ok": True, "defect": guard(defect_item, root, req, did, "reopen", d.by or _who(), d.comment)}
        act("defect-decision", req, {"defect": did, "decision": d.action, "reason": d.comment}, d.by)
        return {"ok": True, "defect": next(x for x in state.load(root, req)["defects"] if x["id"] == did)}

    @app.post("/api/items/{req}/retype", dependencies=[Depends(person)])
    def retype(req: str, r: Retype) -> dict[str, Any]:
        """A person changes the kind of work; the item restarts at the new type's first stage."""
        if not r.comment.strip():
            raise HTTPException(422, "Say why the type changes")
        if runner.active(req):
            raise HTTPException(409, "Agents are running for this item; stop them first")
        act("retype", req, {"type": r.type, "reason": r.comment}, r.by)
        return {"ok": True, "next_stage": state.load(root, req)["current_stage"]}

    @app.post("/api/items/{req}/tasks/{task}/unblock", dependencies=[Depends(person)])
    def unblock(req: str, task: str) -> dict[str, Any]:
        act("unblock", req, {"task": task}, None)
        return {"ok": True, "status": next(t for t in state.load(root, req)["tasks"] if t["id"] == task)["status"]}

    @app.get("/api/pending")
    def pending() -> list[dict[str, Any]]:
        return human.pending(root)

    @app.post("/api/pending/{rid}/confirm", dependencies=[Depends(person)])
    def confirm(rid: str, d: Decision) -> dict[str, Any]:
        """A person confirms a request an agent or a script filed (the action runs now, as this person)."""
        try:
            p = human.take(root, rid)
        except KeyError as e:
            raise HTTPException(404, f"No pending request {rid}") from e
        try:
            return {"ok": True, "message": act(p["action"], p["req"], p["args"], d.by)}
        except HTTPException:
            human.request(root, p["action"], p["req"], p["args"], p["summary"])  # keep it pending if it failed
            raise

    @app.post("/api/pending/{rid}/dismiss", dependencies=[Depends(person)])
    def dismiss(rid: str) -> dict[str, Any]:
        try:
            human.take(root, rid)
        except KeyError as e:
            raise HTTPException(404, f"No pending request {rid}") from e
        return {"ok": True}

    @app.post("/api/items/{req}/run", dependencies=[Depends(person)])
    def run_agents(req: str, force: bool = False) -> dict[str, Any]:
        """Start /sdlc-run for this item: the agents work until the next gate. Held back while a person still
        has something to fix first (force=true runs anyway)."""
        nxt = guard(state.next_action, root, cfg(), req)
        if nxt["action"] not in ("run_stage", "complete_stage"):
            raise HTTPException(409, nxt.get("message") or f"Nothing for agents to do ({nxt['action']})")
        if not force and (found := blockers.blocking(guard(blockers.find, root, cfg(), req))):
            raise HTTPException(409, f"{len(found)} thing{'s' * (len(found) != 1)} need you first: "
                                     + "; ".join(b["title"] for b in found))
        try:
            return runner.start(req).public()
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/api/claude/auth")
    async def claude_auth() -> dict[str, Any]:
        return await asyncio.to_thread(auth_status)

    @app.post("/api/claude/login", dependencies=[Depends(person)])
    def claude_login() -> dict[str, Any]:
        """A person signs Claude Code in again (the sign-in page opens in their browser)."""
        try:
            return start_login()
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e

    @app.get("/api/runs")
    def runs() -> list[dict[str, Any]]:
        return runner.list()

    @app.get("/api/runs/{run_id}/log")
    def run_log(run_id: str) -> dict[str, Any]:
        try:
            return {"run": runner.runs[run_id].public(), "text": runner.tail(run_id)}
        except KeyError as e:
            raise HTTPException(404, f"No run {run_id}") from e

    @app.post("/api/runs/{run_id}/stop", dependencies=[Depends(person)])
    def stop_run(run_id: str, pause: bool = False) -> dict[str, Any]:
        """Stop the agents. With pause=true the work so far is kept and Resume continues where they were."""
        try:
            return runner.stop(run_id, pause).public()
        except KeyError as e:
            raise HTTPException(404, f"No run {run_id}") from e

    @app.post("/api/items/{req}/resume", dependencies=[Depends(person)])
    def resume_run(req: str) -> dict[str, Any]:
        """Continue a paused item: tasks the pause interrupted are made ready again, then the same Claude Code
        conversation carries on (a fresh run if that conversation cannot be found)."""
        if runner.active(req):
            raise HTTPException(409, "Agents are already running for this item")
        last = next((r for r in runner.list() if r["req"] == req), None)
        guard(blockers.reset_tasks, root, req)
        held = [b for b in blockers.blocking(guard(blockers.find, root, cfg(), req)) if b["code"] != "orphan_task"]
        if held:
            raise HTTPException(409, f"{len(held)} thing{'s' * (len(held) != 1)} need you first: "
                                     + "; ".join(b["title"] for b in held))
        session = last.get("session_id") if last and last["status"] == "paused" else None
        try:
            run = runner.start(req, session)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e
        if last and last["status"] == "paused":
            (root / last["log"]).with_suffix(".paused").unlink(missing_ok=True)
            runner.runs[last["id"]].status = "stopped"  # resumed: no longer the paused one
        return run.public()

    @app.get("/api/stream")
    async def stream(request: Request) -> StreamingResponse:
        """Server-sent events: one `data:` line per new line in events.jsonl."""
        path = root / events.EVENTS_FILE

        async def gen():
            pos = path.stat().st_size if path.exists() else 0
            yield "event: hello\ndata: {}\n\n"
            idle = 0
            while not await request.is_disconnected():
                size = path.stat().st_size if path.exists() else 0
                if size < pos:  # file was truncated or replaced
                    pos = 0
                if size > pos:
                    with open(path, "rb") as f:
                        f.seek(pos)
                        chunk = f.read(size - pos)
                    # only consume whole lines; a partial last line is picked up next tick
                    whole = chunk[: chunk.rfind(b"\n") + 1]
                    pos += len(whole)
                    for line in whole.decode(errors="replace").splitlines():
                        if line.strip():
                            yield f"data: {line}\n\n"
                    idle = 0
                else:
                    idle += 1
                    if idle % 30 == 0:
                        yield ": keepalive\n\n"
                await asyncio.sleep(0.5)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    if (STATIC / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

        @app.get("/{full_path:path}")
        def spa(full_path: str) -> HTMLResponse:
            page = (STATIC / "index.html").read_text()  # the per-launch token proves actions come from this page
            return HTMLResponse(page.replace("<head>", f'<head><meta name="sdlc-human" content="{human.dashboard_token()}">', 1),
                                headers={"Cache-Control": "no-store"})

    return app


def create_portfolio_app(paths: list[Path]) -> FastAPI:
    """Read-only dashboard across projects: the same UI, in portfolio mode."""
    from .. import portfolio

    app = FastAPI(title="AI-SDLC portfolio")

    @app.get("/api/mode")
    def mode() -> dict[str, Any]:
        return {"mode": "portfolio"}

    @app.get("/api/portfolio")
    def get_portfolio() -> dict[str, Any]:
        return portfolio.collect(paths)

    if (STATIC / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

        @app.get("/{full_path:path}")
        def spa(full_path: str) -> HTMLResponse:
            return HTMLResponse((STATIC / "index.html").read_text(), headers={"Cache-Control": "no-store"})

    return app


def serve_portfolio(paths: list[Path], host: str = "127.0.0.1", port: int = 8770) -> None:
    import uvicorn

    uvicorn.run(create_portfolio_app(paths), host=host, port=port, log_level="warning")


def serve(root: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    import uvicorn

    uvicorn.run(create_app(root), host=host, port=port, log_level="warning")

