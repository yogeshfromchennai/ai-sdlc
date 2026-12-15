"""Connections a person sets in the dashboard (Settings > Connectors): Jira, GitHub, the agent CLIs and Potpie.

Plain values (URLs, user names, tool paths) are saved in ~/.config/agentic-sdlc/connectors.json. Secrets go to the
operating system's credential store through `keyring` (Windows Credential Manager, macOS Keychain, Secret Service),
never to a file, and are never sent back to the browser. `apply()` puts both into this process's environment,
which is where the Jira, GitHub, Claude and Potpie code reads them, so a change works without a restart.
A value saved here wins over one from the environment or an env file; removing it goes back to that one.
"""

import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SERVICE = "agentic-sdlc"
LOCAL = {"localhost", "127.0.0.1", "::1"}
_lock = threading.RLock()
_base: dict[str, str | None] = {}  # what the environment had before a saved value replaced it


class ConnectorError(Exception):
    pass


def _f(key: str, label: str, kind: str = "text", hint: str = "", optional: bool = False) -> dict[str, Any]:
    return {"key": key, "label": label, "kind": kind, "hint": hint, "optional": optional}


CONNECTORS: dict[str, dict[str, Any]] = {
    "jira": {"title": "Jira", "text": "Where new stories come from.", "fields": [
        _f("JIRA_BASE_URL", "Site URL", "url", "https://your-site.atlassian.net"),
        _f("JIRA_EMAIL", "Account email", hint="Jira Cloud: the email you sign in with", optional=True),
        _f("JIRA_API_TOKEN", "API token", "secret", "Jira Cloud: id.atlassian.com > Security > API tokens", True),
        _f("JIRA_PAT", "Personal access token", "secret", "Only for Jira Server or Data Center", True)]},
    "github": {"title": "GitHub", "text": "Pushes, pull requests and checks.", "fields": [
        _f("GH_TOKEN", "Access token", "secret", "Leave empty to use this PC's gh auth login", True),
        _f("SDLC_GH_BIN", "gh program", "program", "Leave empty to find it on PATH", True)]},
    "claude": {"title": "Claude Code", "text": "Runs every agent.", "fields": [
        _f("SDLC_CLAUDE_BIN", "claude program", "program", "Leave empty to find it on PATH", True)]},
    "copilot": {"title": "GitHub Copilot CLI",
                "text": "Can be connected and checked here, but the dashboard cannot run agents on it yet.", "fields": [
                    _f("SDLC_COPILOT_BIN", "copilot program", "program", "Leave empty to find it on PATH", True)]},
    "potpie": {"title": "Potpie", "text": "The code graph agents look things up in, stored in Neo4j.", "fields": [
        _f("CONTEXT_ENGINE_BACKEND", "Graph store", hint="neo4j"),
        _f("CONTEXT_ENGINE_NEO4J_URI", "Neo4j address", "url", "bolt://127.0.0.1:7687"),
        _f("CONTEXT_ENGINE_NEO4J_USERNAME", "Neo4j user", hint="neo4j"),
        _f("CONTEXT_ENGINE_NEO4J_PASSWORD", "Neo4j password", "secret")]},
}
FIELDS = {f["key"]: {**f, "connector": name} for name, c in CONNECTORS.items() for f in c["fields"]}
PROGRAMS = {"SDLC_GH_BIN": "gh", "SDLC_CLAUDE_BIN": "claude", "SDLC_COPILOT_BIN": "copilot"}
# A saved secret is only ever sent to the address it was saved for
ADDRESS_OF = {"JIRA_API_TOKEN": "JIRA_BASE_URL", "JIRA_PAT": "JIRA_BASE_URL",
              "CONTEXT_ENGINE_NEO4J_PASSWORD": "CONTEXT_ENGINE_NEO4J_URI"}


# ---- storage ----

def path() -> Path:
    own = os.environ.get("SDLC_CONNECTORS_FILE")
    return Path(own) if own else Path.home() / ".config" / "agentic-sdlc" / "connectors.json"


def _load() -> dict[str, Any]:
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        d = {}
    except (OSError, ValueError) as e:
        raise ConnectorError(f"Cannot read {path()}: {e}") from e
    return {"values": dict(d.get("values") or {}), "secrets": list(d.get("secrets") or [])}


def _store(d: dict[str, Any]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def _secret(action: str, key: str, value: str = "") -> str | None:
    """Get, set or delete one secret in the operating system's credential store."""
    try:
        import keyring
        if action == "get":
            return keyring.get_password(SERVICE, key)
        if action == "set":
            keyring.set_password(SERVICE, key, value)
        elif keyring.get_password(SERVICE, key) is not None:
            keyring.delete_password(SERVICE, key)
        return None
    except Exception as e:  # noqa: BLE001 - any backend failure; never fall back to a plain file
        raise ConnectorError(f"This computer's credential store did not work ({type(e).__name__}). "
                             "The secret was not saved anywhere else.") from e


# ---- environment ----

def _put(key: str, value: str | None) -> None:
    if value is None:
        if key in _base:
            old = _base.pop(key)
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
        return
    _base.setdefault(key, os.environ.get(key))
    os.environ[key] = value
    os.environ.pop(f"_SDLC_FROM_FILE_{key}", None)  # so jira.env does not replace it at the next sync


def apply() -> list[str]:
    """Put every saved value into the environment. Returns the names that were set."""
    with _lock:
        d = _load()
        found = {k: v for k, v in d["values"].items() if k in FIELDS}
        for k in d["secrets"]:
            value = _secret("get", k) if k in FIELDS else None
            if value:
                found[k] = value
        for k, v in found.items():
            _put(k, v)
        return sorted(found)


# ---- reading and saving ----

def read() -> list[dict[str, Any]]:
    """Every connector for the Settings page. A secret is only ever reported as set or not."""
    d = _load()
    out = []
    for name, c in CONNECTORS.items():
        fields = []
        for f in c["fields"]:
            saved = f["key"] in d["values"] or f["key"] in d["secrets"]
            current = os.environ.get(f["key"]) or ""
            fields.append({**f, "set": bool(current), "source": "settings" if saved else "env" if current else None,
                           "value": "" if f["kind"] == "secret" else current})
        out.append({"name": name, "title": c["title"], "text": c["text"], "fields": fields})
    return out


def _clean(key: str, value: str) -> str:
    f, v = FIELDS[key], value.strip()
    if re.search(r"[\x00-\x1f\x7f]", v):
        raise ConnectorError(f"{f['label']}: must be one line")
    if key == "JIRA_BASE_URL":
        u = urlparse(v)
        if not u.hostname or u.username or not (u.scheme == "https" or (u.scheme == "http" and u.hostname in LOCAL)):
            raise ConnectorError("Site URL: use a full https:// address, such as https://your-site.atlassian.net")
        v = v.rstrip("/")
    elif f["kind"] == "url":
        u = urlparse(v)
        if not u.hostname or u.username or u.scheme.split("+")[0] not in ("bolt", "neo4j"):
            raise ConnectorError("Neo4j address: use bolt://host:7687 or neo4j://host:7687, without a password in it")
    elif f["kind"] == "program":
        p = Path(v)
        if p.stem.lower() != PROGRAMS[key] or not p.is_absolute() or not p.is_file():
            raise ConnectorError(f"{f['label']}: give the full path of the {PROGRAMS[key]} program on this PC")
        if p.suffix.lower() == ".ps1":
            raise ConnectorError(f"{f['label']}: choose the .exe or .cmd, not the .ps1")
    return v


def save(name: str, values: dict[str, str], clear: list[str] | None = None) -> list[str]:
    """Save the given fields of one connector; `clear` removes saved ones. Returns the names that changed."""
    if name not in CONNECTORS:
        raise ConnectorError(f"Unknown connector {name}")
    clear = clear or []
    if any(k not in FIELDS or FIELDS[k]["connector"] != name for k in [*values, *clear]):
        raise ConnectorError(f"That setting does not belong to {CONNECTORS[name]['title']}")
    new = {k: _clean(k, v) for k, v in values.items() if v.strip()}
    with _lock:
        for secret, address in ADDRESS_OF.items():
            old = os.environ.get(address) or ""
            target = new.get(address, (_base.get(address) or "") if address in clear else old)
            moved = old and target and urlparse(target).netloc.lower() != urlparse(old).netloc.lower()
            if moved and os.environ.get(secret) and secret not in new and secret not in clear:
                raise ConnectorError(f"The address changed, so enter the {FIELDS[secret]['label']} again: "
                                     "the saved one is only sent to the address it was saved for.")
        d = _load()
        changed = []
        for k, v in new.items():
            if FIELDS[k]["kind"] == "secret":
                _secret("set", k, v)
                d["secrets"] = sorted({*d["secrets"], k})
            elif d["values"].get(k) == v:
                continue
            else:
                d["values"][k] = v
            changed.append(k)
        for k in clear:
            if k in new:
                continue
            if k in d["secrets"]:
                _secret("delete", k)
                d["secrets"].remove(k)
                changed.append(k)
            elif d["values"].pop(k, None) is not None:
                changed.append(k)
        _store(d)
        for k in changed:
            _put(k, new.get(k))
        return changed


def import_env() -> list[str]:
    """Save every value that so far only comes from the environment or the env file."""
    pending: dict[str, dict[str, str]] = {}
    for c in read():
        for f in c["fields"]:
            if f["source"] == "env":
                pending.setdefault(c["name"], {})[f["key"]] = os.environ[f["key"]]
    return [k for name, values in pending.items() for k in save(name, values)]


# ---- checks ----

def _run(cmd: list[str], timeout: int = 30) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          stdin=subprocess.DEVNULL)


def _program(key: str) -> str:
    found = shutil.which(os.environ.get(key) or PROGRAMS[key])
    if not found:
        raise ConnectorError(f"{PROGRAMS[key]} was not found. Install it, or give its full path.")
    return found


def test(name: str, root: Path, cfg: dict[str, Any]) -> str:
    """Try the connection with the current values. Returns what answered; raises ConnectorError with the reason."""
    if name not in CONNECTORS:
        raise ConnectorError(f"Unknown connector {name}")
    try:
        return _CHECKS[name](root, cfg)
    except ConnectorError:
        raise
    except subprocess.TimeoutExpired as e:
        raise ConnectorError("No answer in time") from e
    except Exception as e:  # noqa: BLE001 - shown to the person as the reason
        raise ConnectorError(str(e)[:300] or type(e).__name__) from e


def _test_jira(root: Path, cfg: dict[str, Any]) -> str:
    from . import jira

    jira.load_env_file(root)
    j = jira.settings(cfg)
    if not j["base_url"]:
        raise ConnectorError("Enter the site URL first")
    me = jira._get(j, f"/rest/api/{'2' if j['deployment'] == 'server' else '3'}/myself", {})
    return f"Signed in to {urlparse(j['base_url']).hostname} as {me.get('displayName') or 'your account'}"


def _test_github(root: Path, cfg: dict[str, Any]) -> str:
    r = _run([_program("SDLC_GH_BIN"), "api", "user", "--jq", ".login"])
    if r.returncode:
        raise ConnectorError("GitHub did not accept the sign-in. Check the token, or run gh auth login in a terminal. "
                             + r.stderr.strip()[:200])
    return f"Signed in as {r.stdout.strip()} with {'the access token' if os.environ.get('GH_TOKEN') else 'gh auth login'}"


def _version(key: str) -> str:
    r = _run([_program(key), "--version"])
    if r.returncode:
        raise ConnectorError(f"{PROGRAMS[key]} did not start")
    return (r.stdout.strip().splitlines() or ["version unknown"])[0]


def _test_claude(root: Path, cfg: dict[str, Any]) -> str:
    from .dashboard import runner

    version = _version("SDLC_CLAUDE_BIN")
    if not runner.auth_status()["logged_in"]:
        raise ConnectorError(f"{version} is installed but not signed in")
    return f"{version}, signed in"


def _test_copilot(root: Path, cfg: dict[str, Any]) -> str:
    return f"Installed: {_version('SDLC_COPILOT_BIN')}"


def _test_potpie(root: Path, cfg: dict[str, Any]) -> str:
    from . import codegraph

    n = codegraph._neo4j("MATCH (n) RETURN count(n)")[0][0]
    s = codegraph.status(root)
    if not s.get("ok"):
        raise ConnectorError(f"Neo4j answers, but Potpie does not: {s.get('error') or 'run potpie doctor'}")
    return f"Potpie and Neo4j answer ({n} nodes stored)"


_CHECKS = {"jira": _test_jira, "github": _test_github, "claude": _test_claude, "copilot": _test_copilot,
           "potpie": _test_potpie}


def restart_potpie(root: Path) -> None:
    """Potpie's daemon reads its connection only when it starts, so restart it in the background."""
    exe = shutil.which("potpie")
    if exe:
        subprocess.Popen([exe, "daemon", "restart"], cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, env={**os.environ, "PYTHONUTF8": "1"})
