"""Read-only item questions. Only the dashboard constructs evidence and navigation targets."""
import os
import re
from pathlib import Path

from .. import autonomous, blockers, loop_agents, state, usage
from . import evidence


def provider() -> str | None:
    value = os.environ.get("SDLC_FACTORY_PROVIDER")
    return value if value in ("copilot", "claude") else None


def _cost(evs: list[dict], cfg: dict) -> str:
    totals = usage.summarize([e for e in evs if e.get("event") == "usage" and
                              all(evidence._number(e.get(k, 0)) for k in usage.TOKENS) and
                              all(not e.get(k) or evidence.safe_name(e[k]) for k in ("agent", "model", "stage"))], cfg)["total"]
    parts = []
    if totals["tokens"]:
        parts.append(f"{totals['tokens']:,} recorded hook tokens")
        if totals["tokens"] > totals["unpriced_tokens"]:
            parts.append(f"${totals['cost_usd']:.4f} estimated for priced tokens")
        if totals["unpriced_tokens"]:
            parts.append(f"{totals['unpriced_tokens']:,} unpriced tokens")
    for event, label in (("run_finished", "dashboard runs"), ("loop_usage", "loop calls")):
        costs = [e["cost_usd"] for e in evs if e.get("event") == event and evidence._number(e.get("cost_usd"))]
        if costs:
            parts.append(f"${sum(costs):.4f} metered for {label}")
    tokens = [e["tokens"] for e in evs if e.get("event") == "loop_usage" and evidence._number(e.get("tokens"))]
    if tokens:
        parts.append(f"{sum(tokens):,} recorded loop tokens")
    return "; ".join(parts) + ". Estimates and metered costs are not additive." if parts else "No recorded usage or cost."


def _facts(root: Path, cfg: dict, item: dict, evs: list[dict], active: bool, last: str | None) -> dict:
    req = item["id"]
    nxt = state.next_action(root, cfg, req)
    stage = item["current_stage"]
    action = nxt["action"]
    found = blockers.find(root, cfg, req, active)
    held = blockers.blocking(found)
    failed = [t for t in item["tasks"] if t["status"] in ("blocked", "failed")]
    target = "canvas"
    if action == "await_gate":
        why = "A human approval is required."
        step, target = "Review the evidence in Approvals before deciding.", "approvals"
    elif action == "done":
        why, step = "All stages are complete.", "Review the recorded delivery evidence."
    elif action in ("manual", "human_deploy"):
        why, step = "This stage is human-only.", "Review the manual handoff in Live run."
    elif action == "waiting":
        why, step = "Development is waiting on linked items.", "Check the linked items and their approvals."
    elif action == "human_needed" or held:
        why = "The worktree is on another branch." if nxt.get("reason") == "wrong_branch" else (
            f"{len(held)} prerequisites need attention." if held else "The engine requires human intervention.")
        step = "Inspect blockers and failed attempts in Live run before retrying."
    elif active:
        why, step = "Agents are active; no blocking gate is reported.", "Follow the execution canvas."
    elif any(b.get("code") == "agent_help" for b in found):
        why, step = "The last run requested help.", "Review the request for help in Live run."
        target = "activity"
    elif failed:
        why = "No agent is running."
        step = "Review the failed tasks and check results before retrying."
    elif last in ("paused", "failed", "stopped"):
        why, step = f"The last dashboard run {last}.", "Inspect the last run before resuming or retrying."
    else:
        why, step = "No active agent or blocking gate is reported.", "Review the next stage in Live run before starting agents."
    if failed:
        why += f" {len(failed)} failed or blocked task{'s' if len(failed) != 1 else ''}."
    changes = evidence.observations(root, cfg, evs[-2000:])
    paths = list(dict.fromkeys(e["path"] for e in reversed(changes) if e["kind"] == "edit"))
    edits = f"Observed edits in {len(paths)} file{'s' if len(paths) != 1 else ''}." if paths else "No file edits observed."
    verified = sum(e["kind"] == "loop_verified" for e in changes)
    if verified:
        edits += f" {verified} loop verifications recorded."
    edits += " Based on the last 2,000 item events, not a Git diff."
    facts = {
        "status": (f"{(stage or 'complete').capitalize()}: {why}", target),
        "next": (step, target),
        "changes": (edits, "impact"),
        "usage": (_cost(evs, cfg), "canvas"),
        "context": (f"Graph: {evidence.graph_state(root, cfg, req)}. "
                    f"{'Jira import recorded.' if item.get('jira') else 'No Jira import recorded.'}", "context"),
        "checks": (("Last recorded checks passed." if item["checks"]["passed"] else "Last recorded checks failed.")
                   if item.get("checks") else "No checks recorded.", "evidence"),
    }
    # Local detail is never part of the provider prompt.
    details = {"changes": ", ".join(paths[:5])}
    agents = {}
    for row in changes:
        if row["agent"] and row["kind"] in ("usage", "loop_usage") and "tokens" in row:
            name = row["agent"]
            agents[name] = agents.get(name, 0) + row["tokens"]
    if agents:
        details["usage"] = "Recent tokens by role: " + ", ".join(
            f"{name}: {count:,}" for name, count in sorted(agents.items(), key=lambda a: -a[1])[:5])
    if action == "await_gate":
        details["status"] = "Approvers: " + ", ".join(nxt["gate"])
    elif held:
        details["status"] = ", ".join(filter(None, (evidence.safe_name(b.get("code")) for b in held)))
    elif action == "waiting":
        details["status"] = ", ".join(nxt["blocked_by"])
    if failed:
        reasons = (autonomous.dashboard_summary(root, cfg, item) or {}).get("reasons", {})
        details["status"] = (details.get("status", "") + " " + ", ".join(
            f"{t['id']}: {reasons.get(t['id'], t['status'])}" for t in failed[:5])).strip()
    return facts, details


TOPICS = {"usage": r"cost|price|spend|usage|tokens?|credits?|expensive|budget",
          "changes": r"chang|edit|file|impact|touch|diff|modified",
          "checks": r"checks?|tests?|build|verification|passed",
          "context": r"context|graph|input|jira|spec|standard",
          "status": r"why|block|stuck|stall|stop|wait|status|fail|paused|gate|pending|progress",
          "next": r"next|do now|continue|resume|approv|retry|action|start"}


def sensitive(value: str) -> bool:
    return (autonomous._sensitive(value)
            or bool(re.search(r"(?i)https?://|[\w.+-]+@[\w.-]+\.\w+|(?:password|passwd|secret|api[_ -]?key|token)"
                              r"\s*[:=]|bearer\s+\S+|(?:gh[pousr]_|github_pat_|sk-)\S+|-----BEGIN|"
                              r"<(?:think|reasoning|analysis)>|chain.of.thought|private reasoning", value)))


def answer(root: Path, cfg: dict, item: dict, evs: list[dict], active: bool, last: str | None,
           question: str, use_provider: bool) -> dict:
    facts, details = _facts(root, cfg, item, evs, active, last)
    keys = [k for k, pattern in TOPICS.items() if re.search(pattern, question, re.I)]
    if "status" in keys and "next" not in keys:
        keys.append("next")
    mode, note, reply, meter = "local", "", "", {}
    if use_provider:
        engine = provider()
        if not engine:
            raise ValueError("Factory provider is disabled.")
        if sensitive(question):
            raise ValueError("Remove sensitive values, addresses and URLs before sending.")
        payload = {"question": question, "facts": {k: v[0] for k, v in facts.items()},
                   "rules": "Answer this work-item question only from the supplied facts. No tools, commands, links, "
                            "actions, instructions to approve or deploy, or private reasoning. State what is unknown. "
                            'Return JSON only: {"answer":"one short plain-language answer","sources":["fact key"]}.'}
        try:
            result, meter = loop_agents.invoke(engine, payload, 30, 1 if engine == "copilot" else None)
            sources, text = result.get("sources"), result.get("answer")
            if (set(result) != {"answer", "sources"} or not isinstance(sources, list) or not 1 <= len(sources) <= len(facts)
                    or not all(isinstance(k, str) and k in facts for k in sources)
                    or not isinstance(text, str) or not text.strip() or len(text) > 1200 or sensitive(text)
                    or re.search(r"[<>`]|[\x00-\x08\x0b-\x1f]", text)):
                raise loop_agents.Pause("Invalid response")
            keys, reply, mode = list(dict.fromkeys(sources)), text.strip(), engine
        except (loop_agents.Pause, OSError, UnicodeError):
            note = "Provider unavailable or invalid response. Showing local evidence only."
    if not keys:
        note = note or "Local search covers status, changes, checks, usage, context and next actions."
        keys = ["status", "next"]
    return {"mode": mode, "answer": reply, "notice": note, "meter": meter,
            "sources": [{"id": k, "text": (facts[k][0] + " " + details.get(k, "")).strip(),
                         "target": facts[k][1]} for k in keys]}
