"""What each work item cost the agents (USD and working hours), next to an estimate of the same work done by hand.

AI side, measured from events.jsonl:
- cost: the CLI's own total for each finished run; a run with no reported total (running, paused, crashed) counts
  its recorded tokens x list prices instead (see usage.py). Usage outside dashboard runs and the code-graph update
  after a run are included.
- hours: wall-clock time of the runs. Time spent waiting for a person between runs is not counted.

Human side, an ESTIMATE for one backend engineer with 3-5 years of experience, never a measurement:
- planned tasks x hours for their size; before planning, acceptance criteria in the spec x hours each
- plus a share of that for every other stage the item goes through (requirements, design, planning, QA)
Override the numbers in sdlc.config.yaml:

    human_effort:
      hours: {S: 2, M: 5, L: 10, acceptance_criterion: 3}
      overhead: {requirements: 0.08, design: 0.12, planning: 0.05, qa: 0.2}
"""

from datetime import datetime
from pathlib import Path
from typing import Any

from . import state, usage
from .trace import acceptance_criteria

HOURS = {"S": 2.0, "M": 5.0, "L": 10.0, "acceptance_criterion": 3.0}
OVERHEAD = {"requirements": 0.08, "design": 0.12, "planning": 0.05, "qa": 0.2}


def _hours_between(a: str, b: str) -> float:
    return max(0.0, (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600)


def _numbers(defaults: dict[str, float], own: Any) -> dict[str, float]:
    out = dict(defaults)
    for k, v in (own if isinstance(own, dict) else {}).items():
        if k in out and isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
            out[k] = float(v)
    return out


def ai(evs: list[dict[str, Any]], cfg: dict[str, Any], running: set[str], now: str) -> dict[str, dict[str, Any]]:
    """Per item: cost_usd, hours, runs, and whether part of the cost is estimated from tokens."""
    out: dict[str, dict[str, Any]] = {}
    open_runs: dict[str, dict[str, Any]] = {}  # item -> its current run

    def row(req: str) -> dict[str, Any]:
        return out.setdefault(req, {"cost_usd": 0.0, "hours": 0.0, "runs": 0, "estimated": False})

    def close(req: str, end: str, actual: Any = None) -> None:
        run, r = open_runs.pop(req), row(req)
        r["hours"] += _hours_between(run["start"], end)
        r["cost_usd"] += float(actual) if actual is not None else run["tokens_usd"]
        r["estimated"] |= actual is None and run["tokens_usd"] > 0

    for e in evs:
        req, kind = e.get("req"), e.get("event")
        if not req or not e.get("ts"):
            continue
        if kind == "run_started":
            if req in open_runs:  # the dashboard went away mid-run: it lasted until its last sign of life
                close(req, open_runs[req]["last"])
            open_runs[req] = {"start": e["ts"], "last": e["ts"], "tokens_usd": 0.0}
            row(req)["runs"] += 1
        elif kind == "run_finished":
            if req in open_runs:
                close(req, e["ts"], e.get("cost_usd"))
            elif e.get("cost_usd") is not None:
                row(req)["cost_usd"] += float(e["cost_usd"])
        elif kind == "usage":
            c = usage.cost(e.get("model") or "unknown", {k: int(e.get(k) or 0) for k in usage.TOKENS}, cfg) or 0.0
            if req in open_runs:
                open_runs[req]["tokens_usd"] += c
            else:
                row(req)["cost_usd"] += c
                row(req)["estimated"] = True
        elif (str(kind).startswith("codegraph_update") or kind == "loop_usage") and e.get("cost_usd") is not None:
            row(req)["cost_usd"] += float(e["cost_usd"])
        if req in open_runs and kind in ("usage", "tool_use", "agent_start", "agent_stop"):
            open_runs[req]["last"] = e["ts"]
    for req in list(open_runs):
        close(req, now if req in running else open_runs[req]["last"])
    return {k: {**v, "cost_usd": round(v["cost_usd"], 2), "hours": round(v["hours"], 2)} for k, v in out.items()}


def human(root: Path, item: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Estimated hours for the whole item and for the part that is done, or None when there is nothing to base it on."""
    own = cfg.get("human_effort") or {}
    hours, share = _numbers(HOURS, own.get("hours")), _numbers(OVERHEAD, own.get("overhead"))
    stages = item["stages"]
    tasks = [t for t in item["tasks"]]
    sized = [t for t in tasks if t.get("size") in ("S", "M", "L")]
    if sized:
        # tasks added later without a size are review and QA fixes: small
        by = {s: sum((t.get("size") or "S") == s for t in tasks) for s in ("S", "M", "L")}
        build = sum(hours[s] * n for s, n in by.items())
        built = sum(hours.get(t.get("size") or "S", hours["S"]) for t in tasks if t["status"] == "done")
        basis, rough = "planned tasks: " + ", ".join(f"{n} {s}" for s, n in by.items() if n), False
    elif state.item_type(item) in ("task", "bug"):
        n = max(1, len(tasks))
        build, built = hours["M"] * n, hours["M"] * sum(t["status"] == "done" for t in tasks)
        basis, rough = f"{n} task{'s' if n > 1 else ''} without a size, counted as M", True
    else:
        spec = root / "specs" / f"{item['id']}.md"
        acs = acceptance_criteria(spec.read_text(encoding="utf-8")) if spec.exists() else []
        if not acs or stages.get("requirements", {}).get("status") not in ("approved", "awaiting_approval"):
            return None
        build, built = hours["acceptance_criterion"] * len(acs), 0.0
        basis, rough = f"{len(acs)} acceptance criteria (no plan yet)", True
    parts = [{"stage": "development", "hours": round(build, 1)}]
    done = built
    for name, f in share.items():
        status = stages.get(name, {}).get("status", "skipped")
        if status != "skipped" and f:
            parts.append({"stage": name, "hours": round(build * f, 1)})
            done += build * f if status == "approved" else 0
    total = build * (1 + sum(f for n, f in share.items() if stages.get(n, {}).get("status", "skipped") != "skipped"))
    return {"hours": round(total, 1), "done_hours": round(min(done, total), 1), "basis": basis, "rough": rough,
            "parts": parts}


def summarize(root: Path, items: list[dict[str, Any]], evs: list[dict[str, Any]], cfg: dict[str, Any],
              running: set[str], now: str) -> dict[str, Any]:
    spent = ai(evs, cfg, running, now)
    return {i["id"]: {"ai": spent.get(i["id"]), "human": human(root, i, cfg)} for i in items}
