"""Jira intake: pull stories from Jira and turn each new one into a work item (REQ-xxx).

Configured in sdlc.config.yaml:

    integrations:
      tracker: jira
      jira:
        base_url: https://your-site.atlassian.net   # or env JIRA_BASE_URL
        deployment: cloud                           # cloud (REST v3) | server (Server/Data Center, REST v2)
        jql: project = SAI AND issuetype = Story AND sprint in openSprints() AND status = "To Do"
        poll_minutes: 5                             # 0 = only when asked (`sdlc jira sync`)
        auto_start: false                           # dashboard starts the agents on each imported item
        max_per_sync: 20
        type_map: {Story: feature, Bug: bug, Task: task, Improvement: change}
        label_map: {bug: bug}                       # a label overrides the issue type

Credentials never go in the config file, only in the environment of whoever runs `sdlc`:
    Cloud:            JIRA_EMAIL + JIRA_API_TOKEN   (basic auth)
    Server/DC:        JIRA_PAT                      (bearer personal access token)

Imported keys are remembered in .sdlc/jira.json, so a story is imported once even if it stays in the JQL.
"""

import base64
import hashlib
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import events, state

MAP_FILE = ".sdlc/jira.json"
DEFAULT_TYPE_MAP = {"story": "feature", "epic": "feature", "bug": "bug", "defect": "bug", "task": "task",
                    "sub-task": "task", "subtask": "task", "improvement": "change", "change": "change"}
FIELDS = ["summary", "description", "issuetype", "status", "priority", "labels", "reporter", "assignee",
          "fixVersions", "parent"]
_lock = threading.Lock()


class JiraError(Exception):
    pass


# ---- config and credentials ----

def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    j = dict(((cfg.get("integrations") or {}).get("jira")) or {})
    j["base_url"] = (os.environ.get("JIRA_BASE_URL") or j.get("base_url") or "").rstrip("/")
    j.setdefault("deployment", "cloud")
    j.setdefault("poll_minutes", 5)
    j.setdefault("auto_start", False)
    j.setdefault("max_per_sync", 20)
    return j


def enabled(cfg: dict[str, Any]) -> bool:
    return (cfg.get("integrations") or {}).get("tracker") == "jira"


ENV_FILE = "jira.env"  # optional KEY=value lines next to sdlc.config.yaml; keep it out of git


def load_env_file(root: Path) -> None:
    """Fill JIRA_* variables the environment does not already set from <root>/jira.env (re-read every sync,
    so a file created after the dashboard started is picked up at the next poll)."""
    p = Path(os.environ.get("JIRA_ENV_FILE") or root / ENV_FILE)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.strip().partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if sep and key in ("JIRA_EMAIL", "JIRA_API_TOKEN", "JIRA_PAT", "JIRA_BASE_URL") and value:
            if not os.environ.get(key) or os.environ.get(f"_SDLC_FROM_FILE_{key}"):
                os.environ[key] = value
                os.environ[f"_SDLC_FROM_FILE_{key}"] = "1"


def _auth_header() -> str:
    pat = os.environ.get("JIRA_PAT")
    if pat:
        return f"Bearer {pat}"
    email, token = os.environ.get("JIRA_EMAIL"), os.environ.get("JIRA_API_TOKEN")
    if email and token:
        return "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()
    raise JiraError("No Jira credentials: add them in the dashboard under Settings > Connectors > Jira, or set "
                    "JIRA_EMAIL and JIRA_API_TOKEN (Cloud) or JIRA_PAT (Server/DC) in the environment that runs `sdlc`")


def _check(j: dict[str, Any]) -> None:
    if not j["base_url"]:
        raise JiraError("integrations.jira.base_url is not set (or set JIRA_BASE_URL)")
    if not j.get("jql"):
        raise JiraError("integrations.jira.jql is not set: say which stories to pull")
    if j["deployment"] not in ("cloud", "server"):
        raise JiraError("integrations.jira.deployment must be 'cloud' or 'server'")


# ---- HTTP ----

def _get(j: dict[str, Any], path: str, params: dict[str, Any]) -> dict[str, Any]:
    url = f"{j['base_url']}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Authorization": _auth_header(), "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        hint = " (check the credentials)" if e.code in (401, 403) else ""
        raise JiraError(f"Jira answered {e.code}{hint}: {body}") from e
    except urllib.error.URLError as e:
        raise JiraError(f"Cannot reach Jira at {j['base_url']}: {e.reason}") from e


def search(j: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    """Issues matching the JQL, oldest first, at most `limit`."""
    jql = j["jql"] if "order by" in j["jql"].lower() else f"{j['jql']} ORDER BY created ASC"
    out: list[dict[str, Any]] = []
    if j["deployment"] == "cloud":  # /rest/api/3/search/jql pages with nextPageToken
        token = None
        while len(out) < limit:
            params = {"jql": jql, "fields": ",".join(FIELDS), "maxResults": min(50, limit - len(out))}
            if token:
                params["nextPageToken"] = token
            page = _get(j, "/rest/api/3/search/jql", params)
            out += page.get("issues", [])
            token = page.get("nextPageToken")
            if page.get("isLast", True) or not token:
                break
    else:  # Server/DC: /rest/api/2/search pages with startAt
        start = 0
        while len(out) < limit:
            page = _get(j, "/rest/api/2/search", {"jql": jql, "fields": ",".join(FIELDS),
                                                  "maxResults": min(50, limit - len(out)), "startAt": start})
            issues = page.get("issues", [])
            out += issues
            start += len(issues)
            if not issues or start >= page.get("total", 0):
                break
    return out[:limit]


# ---- issue → work item ----

def adf_text(node: Any) -> str:
    """Plain text from Atlassian Document Format (Cloud descriptions); Server sends a plain string."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    kind = node.get("type")
    if kind == "text":
        return node.get("text", "")
    if kind == "hardBreak":
        return "\n"
    inner = "".join(adf_text(c) for c in node.get("content", []))
    if kind in ("mention", "emoji"):
        return (node.get("attrs") or {}).get("text", "")
    if kind == "listItem":
        return f"- {inner.strip()}\n"
    if kind in ("paragraph", "heading", "codeBlock", "blockquote", "rule"):
        prefix = "#" * int((node.get("attrs") or {}).get("level", 0)) + " " if kind == "heading" else ""
        return f"{prefix}{inner.strip()}\n\n"
    return inner


DEFAULT_LABEL_MAP = {"bug": "bug", "defect": "bug"}


def work_type(j: dict[str, Any], issuetype: str, labels: list[str] | None = None) -> str:
    """A label in label_map wins (projects without a Bug type label bugs instead), then type_map, then defaults."""
    label_map = {**DEFAULT_LABEL_MAP, **{k.lower(): v for k, v in (j.get("label_map") or {}).items()}}
    for label in labels or []:
        if label.lower() in label_map:
            return label_map[label.lower()]
    custom = {k.lower(): v for k, v in (j.get("type_map") or {}).items()}
    return custom.get(issuetype.lower()) or DEFAULT_TYPE_MAP.get(issuetype.lower(), "feature")


def request_text(j: dict[str, Any], issue: dict[str, Any]) -> str:
    f = issue.get("fields") or {}
    key = issue["key"]
    lines = [f"Jira {key}: {f.get('summary', '')}", f"{j['base_url']}/browse/{key}", ""]
    meta = [("Type", (f.get("issuetype") or {}).get("name")), ("Status", (f.get("status") or {}).get("name")),
            ("Priority", (f.get("priority") or {}).get("name")), ("Labels", ", ".join(f.get("labels") or [])),
            ("Reporter", (f.get("reporter") or {}).get("displayName")),
            ("Parent", (f.get("parent") or {}).get("key")),
            ("Fix versions", ", ".join(v.get("name", "") for v in f.get("fixVersions") or []))]
    lines += [f"{k}: {v}" for k, v in meta if v]
    desc = adf_text(f.get("description")).strip()
    lines += ["", desc or "(no description in Jira)"]
    return "\n".join(lines)


def _load_map(root: Path) -> dict[str, str]:
    p = root / MAP_FILE
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save_map(root: Path, m: dict[str, str]) -> None:
    p = root / MAP_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(m, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)


@contextmanager
def _import_lock(root: Path):
    # The CLI, the dashboard poller and an explicit import share one key-to-item map.
    folder = root / ".sdlc" / "run"
    folder.mkdir(parents=True, exist_ok=True)
    with _lock, (folder / "jira.lock").open("a+") as lock:
        state.fcntl.flock(lock, state.fcntl.LOCK_EX)
        yield


def _known(root: Path) -> dict[str, str]:
    known = _load_map(root)
    for item in state.load_all(root):
        key = (item.get("jira") or {}).get("key")
        if key:
            known.setdefault(key, item["id"])
    return known


def _key(j: dict[str, Any], value: str) -> str:
    prefix = j["base_url"] + "/browse/"
    key = value.strip()
    if key.startswith(prefix):
        key = key[len(prefix):].split("?", 1)[0].split("#", 1)[0].rstrip("/")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}-[1-9][0-9]{0,15}", key):
        raise JiraError("Use an issue key or a /browse/ link from the configured Jira site.")
    return key.upper()


def _preview(j: dict[str, Any], issue: dict[str, Any], known: dict[str, str]) -> dict[str, Any]:
    f = issue["fields"]
    key = _key(j, issue["key"])
    kind = (f.get("issuetype") or {}).get("name") or "Story"
    wtype = work_type(j, kind, f.get("labels"))
    revision = hashlib.sha256(json.dumps([j["base_url"], wtype, issue["fields"]], sort_keys=True).encode()).hexdigest()
    return {"key": key, "title": (f.get("summary") or "").strip() or key, "kind": kind, "type": wtype,
            "description": adf_text(f.get("description")).strip()[:8000], "revision": revision,
            "status": (f.get("status") or {}).get("name"), "priority": (f.get("priority") or {}).get("name"),
            "assignee": (f.get("assignee") or {}).get("displayName"), "req": known.get(key)}


def _selection(j: dict[str, Any], key: str) -> list[dict[str, Any]]:
    # Only a validated key can narrow the operator's query. Never fetch a submitted URL.
    query = j["jql"]
    # Skip quoted literals containing "order by"; only remove the sort clause.
    for part in re.finditer(r'''\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|(\s+order\s+by\s+)''', query, re.I):
        if part.group(1):
            query = query[:part.start()]
            break
    rows = search({**j, "jql": f'({query}) AND key = "{key}"'}, 1)
    if not rows or rows[0]["key"] != key:
        raise JiraError("Story not found in the configured Jira query. Check the key or refresh the inbox.")
    return rows


def inbox(root: Path, cfg: dict[str, Any], reference: str = "") -> dict[str, Any]:
    load_env_file(root)
    j = settings(cfg)
    _check(j)
    key = _key(j, reference) if reference else ""
    known = _known(root)
    if key in known:
        return {"stories": [], "existing": known[key]}
    rows = _selection(j, key) if key else search(j, 101)
    return {"stories": [_preview(j, issue, known) for issue in rows[:100]], "limited": len(rows) > 100}


def sync(root: Path, cfg: dict[str, Any], dry_run: bool = False, *,
         selected: str | None = None, revision: str | None = None) -> dict[str, Any]:
    """Import the stories in the JQL that have no work item yet. Returns what was imported and skipped."""
    from .cli import new_work  # cli imports many modules; import late to avoid a cycle

    load_env_file(root)
    j = settings(cfg)
    _check(j)
    key = _key(j, selected) if selected is not None else None
    with _import_lock(root):
        known = _known(root)
        if key is not None:
            if key in known:
                return {"existing": known[key]}
            issues = _selection(j, key)
            if _preview(j, issues[0], known)["revision"] != revision:
                raise JiraError("This story changed. Refresh and review it again before importing.")
        else:
            issues = search(j, int(j["max_per_sync"]) + len(known))
        already = sum(1 for i in issues if i["key"] in known)
        fresh = [i for i in issues if i["key"] not in known][:1 if key else int(j["max_per_sync"])]
        imported, failed = [], []
        for issue in fresh:
            f = issue.get("fields") or {}
            key, summary = issue["key"], (f.get("summary") or "").strip() or issue["key"]
            if key in known:
                continue
            wtype = work_type(j, (f.get("issuetype") or {}).get("name", "Story"), f.get("labels"))
            if dry_run:
                imported.append({"key": key, "title": summary, "type": wtype})
                continue
            link = {"key": key, "url": f"{j['base_url']}/browse/{key}", "status": (f.get("status") or {}).get("name"),
                    "issuetype": (f.get("issuetype") or {}).get("name")}
            try:
                made = new_work(root, cfg, f"{key}: {summary}", wtype, [], request_text(j, issue), f"Jira {key}",
                                via="through the Jira intake", jira=link)
            except state.StateError as e:
                failed.append({"key": key, "error": str(e)})
                continue
            known[key] = made["req"]
            _save_map(root, known)
            events.emit(root, "jira_imported", req=made["req"], source="jira", by=f"Jira {key}",
                        detail=f"{key} → {made['req']} ({wtype}): {summary}")
            imported.append({"key": key, "req": made["req"], "title": summary, "type": wtype})
        return {"matched": len(issues), "already_imported": already, "imported": imported, "failed": failed,
                "dry_run": dry_run}


def status(root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    load_env_file(root)
    j = settings(cfg)
    creds = ("JIRA_PAT" if os.environ.get("JIRA_PAT") else
             "JIRA_EMAIL + JIRA_API_TOKEN" if os.environ.get("JIRA_EMAIL") and os.environ.get("JIRA_API_TOKEN")
             else None)
    return {"enabled": enabled(cfg), "base_url": j["base_url"] or None, "deployment": j["deployment"],
            "jql": j.get("jql"), "poll_minutes": j["poll_minutes"], "auto_start": j["auto_start"],
            "credentials": creds, "imported": _load_map(root), "last": _last.get(str(root))}


# ---- background polling (dashboard) ----

_last: dict[str, dict[str, Any]] = {}


def record(root: Path, result: dict[str, Any] | None, error: str | None) -> None:
    _last[str(root)] = {"at": events.now(), "error": error,
                        "imported": [i.get("key") for i in (result or {}).get("imported", [])]}


def start_poller(root: Path, cfg_fn, on_import=None) -> threading.Event | None:
    """Poll Jira every poll_minutes in a daemon thread. `on_import(req)` runs for each new item (auto_start)."""
    cfg = cfg_fn()
    if not enabled(cfg) or float(settings(cfg)["poll_minutes"] or 0) <= 0:
        return None
    stop = threading.Event()

    def loop() -> None:
        last_error = None
        while not stop.is_set():
            c = cfg_fn()
            j = settings(c)
            try:
                result = sync(root, c)
                record(root, result, None)
                last_error = None
                if on_import and j["auto_start"]:
                    for i in result["imported"]:
                        on_import(i["req"])
            except Exception as e:  # noqa: BLE001 — a poll failure must never stop the dashboard
                record(root, None, str(e))
                if str(e) != last_error:  # one event per new kind of failure, not one every poll
                    events.emit(root, "jira_sync_failed", source="jira", detail=str(e)[:300])
                last_error = str(e)
            stop.wait(max(0.5, float(j["poll_minutes"] or 5)) * 60)

    threading.Thread(target=loop, name="jira-poller", daemon=True).start()
    return stop
