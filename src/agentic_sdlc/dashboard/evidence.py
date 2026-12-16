"""Item-local metadata for the execution canvas and Context Explorer. No file contents or tool output."""
import math
import re
from datetime import datetime
from pathlib import Path

from .. import autonomous, codegraph, config, standards, state, usage
from ..loop_agents import Pause
from ..stages import STAGES, stage_of_agent


def safe_name(value: object) -> str | None:
    if (isinstance(value, str) and re.fullmatch(r"[\w.:/-]{1,90}", value)
            and not autonomous._sensitive(value)):
        return value
    return None


def relative(root: Path, value: object) -> str | None:
    if not isinstance(value, str) or not value or len(value) > 240:
        return None
    value = value.replace("\\", "/")
    if Path(value).is_absolute():
        try:
            value = Path(value).relative_to(root).as_posix()
        except ValueError:
            return None
    if (not re.fullmatch(r"[\w./ -]+", value) or ".." in value or value.startswith("/")
            or re.search(r"(?i)(?:^|/)(?:\.git|\.env|\.sdlc/run|\.sdlc/state)|(?:secret|password|credential|\.pem|\.key)", value)
            or autonomous._sensitive(value)):
        return None
    return value


def graph_state(root: Path, cfg: dict, req: str) -> str:
    if ((cfg.get("integrations") or {}).get("code_graph") or {}).get("tool") != "potpie":
        return "Not configured"
    data = codegraph.update_state(root)
    if not isinstance(data, dict):
        return "Unknown"
    active, last, branches = (data.get(k) or {} for k in ("running", "last", "branches"))
    if not all(isinstance(part, dict) for part in (active, last, branches)):
        return "Unknown"
    if active.get("req") == req:
        return "Update in progress"
    if last.get("req") == req and last.get("ok") is False:
        return "Last update failed"
    revision = branches.get(req)
    if not revision:
        return "No recorded branch snapshot"
    head = codegraph._git(root, "rev-parse", "--verify", f"refs/heads/sdlc/{req}")
    if not head:
        return "Branch unavailable"
    return "Matches branch tip" if head == revision else "Stale: branch tip differs"


def _references(root: Path, cfg: dict, item: dict) -> dict:
    rows = []
    req = item["id"]
    loop = bool((cfg.get("autonomous_loop") or {}).get("enabled"))
    stage = item["current_stage"]
    planned = state._inputs_for(stage, item) if stage else []
    try:
        required = autonomous.context_documents(root, cfg, item) if loop else []
        roles = config.work_type(cfg, state.item_type(item))["steps"]
        agents = [step.agent for s in STAGES if s.name == stage for step in roles.get(stage, s.steps)
                  if step.when != "ui" or state.has_ui(root, item, cfg)]
        if loop:
            agents += ["dev-coder", "dev-code-reviewer"]
        rules = {s["path"] for s in standards.resolve(root, cfg) if s["all"] or set(agents).intersection(s["agents"])}
        choices = autonomous.optional_documents(root, cfg, item)
    except (OSError, UnicodeError, Pause):
        return {"references": [], "warning": "Cannot inspect configured inputs. Check paths and project standards."}
    try:
        pin = autonomous.context_pin(root, req)
    except Pause:
        pin = {"id": "invalid"}
    pinned = False
    for name in dict.fromkeys([*required, *planned, *sorted(rules), *choices.values()]):
        path = relative(root, name)
        if not path:
            continue
        source = "Standards" if name in rules else "Specification" if name.startswith("specs/") else "Workflow files"
        key = next((k for k, p in choices.items() if p == name), None)
        row = {"path": path, "source": source, "required": name in required, "planned": name in planned}
        try:
            file = autonomous._file(root, path)
            if not file.is_file():
                row["state"] = "Missing"
            elif key:
                digest = autonomous._digest(autonomous.optional_text(root, path))
                pinned = pinned or (pin.get("id") == key and pin.get("digest") == digest)
                row.update(id=key, digest=digest, state="Pinned" if pin.get("id") == key and pinned else "Excluded")
            else:
                row["state"] = "Present"
        except (Pause, OSError, UnicodeError):
            row["state"] = "Unavailable"
        rows.append(row)
    return {"references": rows, "has_pin": bool(pin), "stale": bool(pin) and not pinned, "enabled": loop}


def _number(n: object) -> bool:
    return type(n) in (int, float) and 0 <= n < 10**15 and math.isfinite(n)


def _stamp(value: object) -> str | None:
    if isinstance(value, str) and len(value) <= 40:
        try:
            return datetime.fromisoformat(value).isoformat()
        except ValueError:
            return None
    return None


def observations(root: Path, cfg: dict, evs: list[dict]) -> list[dict]:
    rows = []
    for index, e in enumerate(evs):
        kind = e.get("event")
        if kind not in ("agent_start", "agent_stop", "tool_use", "usage", "loop_usage", "loop_dispatch",
                        "loop_verified", "task_fail", "task_start", "task_review", "task_done", "task_unblock",
                        "gate_waiting", "gate_rejected", "gate_approved", "stage_started", "stage_done", "run_finished"):
            continue
        agent = safe_name((safe_name(e.get("agent")) or "").split(":")[-1])
        row = {"index": index, "kind": kind, "at": _stamp(e.get("ts")),
               "stage": safe_name(e.get("stage")) or stage_of_agent(agent or ""),
               "agent": agent, "task": safe_name(e.get("task"))}
        if kind == "tool_use":
            if e.get("tool") not in ("Read", "Edit", "MultiEdit", "NotebookEdit", "Write"):
                continue
            path = relative(root, e.get("detail"))
            if not path:
                continue
            row.update(path=path, kind="read" if e["tool"] == "Read" else "edit")
        elif kind in ("agent_start", "agent_stop") and safe_name(e.get("agent_id")):
            row["run"] = autonomous._digest(e["agent_id"])[:16]
        elif kind == "usage":
            model = safe_name(e.get("model"))
            if model:
                row["model"] = model
            tokens = {k: e[k] for k in usage.TOKENS if _number(e.get(k))}
            if tokens:
                row.update(tokens=sum(tokens.values()), estimate=usage.cost(model or "unknown", tokens, cfg))
        elif kind in ("loop_usage", "run_finished"):
            row.update({k: e[k] for k in ("tokens", "cost_usd", "elapsed_seconds", "credits") if _number(e.get(k))})
        elif kind == "loop_dispatch":
            m = e.get("context_manifest")
            if isinstance(m, dict):
                row["manifest"] = {key: [path for p in m[key][:100] if (path := relative(root, p))]
                                   for key in ("documents", "files", "read_only_tests", "candidate")
                                   if isinstance(m.get(key), list)}
                row.update(graph=m.get("graph") is True, feedback=m.get("feedback") is True,
                           previous=m.get("previous") is True, attempt=m.get("attempt") if _number(m.get("attempt")) else None)
        rows.append(row)
    return rows


def inspect(root: Path, cfg: dict, item: dict, events: list[dict]) -> dict:
    wt = config.work_type(cfg, state.item_type(item))
    roles = {}
    for s in STAGES:
        for step in wt["steps"].get(s.name, s.steps):
            roles[f"{s.name}:{step.agent}"] = {"model": safe_name(config.agent_model(cfg, step.agent)),
                                                "output": step.output.format(req=item["id"])}
    def names(paths):
        return [name for path in paths if (name := relative(root, path))]

    options = cfg.get("autonomous_loop") or {}
    overrides = (options.get("files") or {}) if options.get("enabled") else {}

    def scope(task):
        explicit = overrides.get(f"{item['id']}/{task['id']}")
        if not explicit and task.get("area") == "fix":
            explicit = overrides.get(f"{item['id']}/fix")
        return names(explicit or task["files"])

    rows = observations(root, cfg, events[-2000:])
    for row in rows:
        row["index"] += max(0, len(events) - 2000)
    return {**_references(root, cfg, item), "roles": roles, "graph": graph_state(root, cfg, item["id"]),
            "scope": {t["id"]: scope(t) for t in item["tasks"]},
            "artifacts": {s: names(st["artifacts"]) for s, st in item["stages"].items()},
            "ready": [t["id"] for t in state.ready_tasks(item, cfg)],
            "events": rows, "limited": len(events) > 2000}
