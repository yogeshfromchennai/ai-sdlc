"""One-shot, stdin-only providers for the opt-in Development loop."""
from __future__ import annotations

import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

ENGINES = {
    "copilot": ["copilot", "-p", "Answer the request on stdin with JSON only. Do not use tools.",
                "--available-tools", "--no-ask-user", "--no-custom-instructions", "--no-auto-update",
                "--disable-builtin-mcps", "--deny-tool=shell", "--deny-tool=write", "--silent",
                "--no-color", "--usage-output-file", "usage.json"],
    "claude": ["claude", "-p", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
               "--output-format", "json"],
    "codex": ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "--json", "-"],
    "gemini": ["gemini", "-p", "Answer stdin as JSON only; no tools.", "--approval-mode", "plan",
               "--output-format", "json"],
    "generic": [],
}
AUTH = {"copilot": ("COPILOT_GITHUB_TOKEN",), "claude": ("ANTHROPIC_API_KEY",),
        "codex": ("CODEX_API_KEY",), "gemini": ("GEMINI_API_KEY",), "generic": ()}
DEFAULTS = {"max_attempts": 3, "max_iterations": 12, "max_run_minutes": 90, "max_task_minutes": 20,
            "timeout_seconds": 300, "max_replans": 1, "max_identical_failures": 2,
            "max_pr_rounds": 2, "max_tokens": None, "max_cost_usd": None, "max_credits": None}


MAX_OUTPUT = 2_000_000


class Pause(Exception):
    """A static, safe diagnostic for the operator, never provider or command output."""


def validate_options(opts: dict) -> None:
    if not isinstance(opts, dict) or set(opts) - {"enabled", "engine", "limits", "files"}:
        raise ValueError("expected enabled, engine, limits and/or files")
    if type(opts.get("enabled", False)) is not bool:
        raise ValueError("enabled must be a boolean")
    engines, limits, files = (opts.get(k, {}) for k in ("engine", "limits", "files"))
    if not isinstance(engines, dict) or set(engines) - {"primary", "reviewer"} or any(
            not isinstance(e, str) or e not in ENGINES for e in engines.values()):
        raise ValueError("engine.primary/reviewer must be copilot, claude, codex, gemini or generic")
    if not isinstance(limits, dict) or set(limits) - DEFAULTS.keys():
        raise ValueError("unknown loop limit")
    for name, n in limits.items():
        fractional = name in ("max_cost_usd", "max_credits", "timeout_seconds", "max_run_minutes", "max_task_minutes")
        if (type(n) not in (int, float) or not math.isfinite(n) or n <= 0 or
                (not fractional and type(n) is not int)):
            raise ValueError(f"invalid positive limit: {name}")
    if not isinstance(files, dict) or any(
        not isinstance(k, str) or not re.fullmatch(r"REQ-\d+/(T\d+|fix)", k) or not isinstance(v, list)
        or not v or not all(isinstance(p, str) and p for p in v) for k, v in files.items()
    ):
        raise ValueError("files must map REQ-n/Tn to lists of exact paths")


def clean_env(*allow: str) -> dict[str, str]:
    keep = {"PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "TMP", "TEMP", "LANG", "JAVA_HOME", *allow}
    return {**{k: v for k, v in os.environ.items() if k.upper() in keep},
            "PYTHONUTF8": "1", "NO_COLOR": "1", "GIT_TERMINAL_PROMPT": "0", "CI": "true"}


def tool_env() -> dict[str, str]:
    """For the project's own checks: build tools also need to find their caches and settings (Maven, npm, NuGet).
    Still only named variables, so tokens in the launcher's environment are not passed on."""
    return clean_env("HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "COMSPEC", "SYSTEMDRIVE",
                     "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
                     "OS", "M2_HOME", "MAVEN_HOME", "MAVEN_USER_HOME", "GRADLE_USER_HOME")


def split_command(cmd: str) -> list[str]:
    """A configured command as arguments. On Windows a backslash is a path separator, not an escape."""
    try:
        if os.name != "nt":
            return shlex.split(cmd)
        return [a.replace('"', "") for a in shlex.split(cmd, posix=False)]
    except ValueError:
        raise Pause("infrastructure: malformed check command") from None


def _program(name: str, cwd: Path, env: dict) -> str | None:
    """A path (./mvnw, .\\mvnw.cmd) is relative to the folder the command runs in; a bare name comes from PATH."""
    if "/" in name or (os.name == "nt" and "\\" in name):
        return shutil.which(str((cwd / name).resolve()))
    return shutil.which(name, path=env.get("PATH", ""))


def _kill(proc: subprocess.Popen) -> None:
    """The process and everything it started: mvnw.cmd and npm.cmd do the work in child processes."""
    if os.name == "nt":
        subprocess.run([str(Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32" / "taskkill.exe"),
                        "/F", "/T", "/PID", str(proc.pid)], capture_output=True, stdin=subprocess.DEVNULL, check=False)
        proc.kill()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def execute(argv: list[str], cwd: Path, env: dict, timeout: float, data: str = "", *,
            diagnostics: bool = False, scripts: bool = False) -> tuple[int, str]:
    """No prompt arguments, interactive input, stderr logging or unbounded memory capture. No shell either, except
    that Windows runs a .cmd/.bat through cmd.exe: only with `scripts` (the project's configured checks, such as
    mvnw.cmd and npm, never a provider), and never with characters cmd.exe would interpret."""
    exe = _program(argv[0], cwd, env)
    script = bool(exe) and Path(exe).suffix.lower() in (".cmd", ".bat")
    if not exe or Path(exe).suffix.lower() == ".ps1" or (script and not scripts):
        raise Pause("infrastructure: native executable unavailable; check PATH or provider prefix")
    if script and any(re.search(r'["%^&|<>!\r\n]', a) for a in argv[1:]):
        raise Pause("infrastructure: a check that runs a .cmd may not use shell characters in its arguments")
    with tempfile.TemporaryFile() as out:
        with subprocess.Popen([str(Path(exe).resolve()), *argv[1:]], cwd=cwd, env=env, stdin=subprocess.PIPE,
                              stdout=out, stderr=out if diagnostics else subprocess.DEVNULL,
                              start_new_session=os.name != "nt") as proc:
            try:
                proc.communicate(data.encode(), timeout=timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
                _kill(proc)
                proc.wait()
                raise Pause("interrupted" if isinstance(exc, KeyboardInterrupt) else "infrastructure: timeout") from None
        size = out.seek(0, os.SEEK_END)
        if size > MAX_OUTPUT and not diagnostics:
            raise Pause("infrastructure: excessive command output")
        out.seek(max(0, size - MAX_OUTPUT))  # a check's log may be long (Maven, Spring): its end says what failed
        return proc.returncode, out.read().decode("utf-8", "replace")


def _prefix(engine: str) -> list[str]:
    key = f"SDLC_LOOP_{engine.upper()}_ARGV"
    if key not in os.environ:
        if engine == "generic":
            raise Pause("infrastructure: set SDLC_LOOP_GENERIC_ARGV to a trusted JSON argv")
        program = os.environ.get("SDLC_CLAUDE_BIN") if engine == "claude" else None  # as the dashboard's runs
        return [program, *ENGINES[engine][1:]] if program else ENGINES[engine]
    try:
        prefix = json.loads(os.environ[key])
    except ValueError:
        raise Pause("infrastructure: malformed provider prefix") from None
    if (not isinstance(prefix, list) or not prefix or not all(isinstance(a, str) and a for a in prefix)
            or not Path(prefix[0]).is_absolute() or any(a.split("=")[0] in {
                "--yolo", "--allow-all-tools", "--allow-all", "--dangerously-skip-permissions",
                "--dangerously-bypass-approvals-and-sandbox", "--resume", "--continue"
            } for a in prefix)):
        raise Pause("infrastructure: invalid provider prefix")
    return [*prefix, *ENGINES[engine][1:]]


def _claude_login() -> bool:
    """Use the claude.ai login of `claude` instead of an API key: no key is set, or the user asked for the login."""
    return not os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("SDLC_RUN_AUTH") == "login"


def _answer(text: str) -> dict:
    """The JSON object a model replied with, also when it wrapped it in a code fence."""
    m = re.fullmatch(r"\s*```(?:json)?\s*\n(.*)\n\s*```\s*", text, re.DOTALL)
    return json.loads(m.group(1) if m else text)


def _unpack(engine: str, text: str, folder: Path) -> tuple[dict, dict]:
    if engine == "copilot":
        usage = folder / "usage.json"
        meta = json.loads(usage.read_text(encoding="utf-8")) if usage.is_file() and usage.stat().st_size < 100000 else {}
        return _answer(text), meta
    if engine == "codex":
        stream = [json.loads(line) for line in text.splitlines() if line.strip()]
        if stream[-1]["type"] != "turn.completed":
            raise ValueError("unfinished")
        messages = [x["item"]["text"] for x in stream if x["type"] == "item.completed"
                    and x["item"]["type"] == "agent_message"]
        return _answer(messages[-1]), stream[-1].get("usage", {})
    envelope = json.loads(text)
    if engine == "generic":
        return envelope["result"], envelope.get("usage", {})
    if envelope.get("is_error") or envelope.get("error"):
        raise ValueError("provider error")
    if engine == "gemini":
        models = envelope.get("stats", {}).get("models", {})
        totals = [m["tokens"]["total"] for m in models.values()] if models else []
        return _answer(envelope["response"]), {"tokens": sum(totals)} if totals else {}
    return _answer(envelope["result"]), {**envelope.get("usage", {}), "cost_usd": envelope.get("total_cost_usd")}


def _metrics(raw: dict) -> dict:
    tokens = raw.get("tokens", raw.get("total_tokens", raw.get("totalTokens")))
    if tokens is None and "input_tokens" in raw and "output_tokens" in raw:
        tokens = sum(raw.get(k, 0) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                           "cache_read_input_tokens"))
    values = {"tokens": tokens, "cost_usd": raw.get("cost_usd"),
              "credits": raw.get("credits", raw.get("aiCredits", raw.get("ai_credits")))}
    return {k: v for k, v in values.items()
            if type(v) in (float, int) and math.isfinite(v) and v >= 0 and (k != "tokens" or type(v) is int)}


def invoke(engine: str, payload: dict, timeout: float, credits: float | None,
           model: str | None = None) -> tuple[dict, dict]:
    argv = _prefix(engine)
    if engine == "claude" and model:
        argv = [*argv, "--model", model]
    if engine == "copilot" and credits is not None:
        argv = [*argv, "--max-ai-credits", str(credits)]
    with tempfile.TemporaryDirectory(prefix="sdlc-agent-") as tmp:
        env = {**clean_env(*AUTH[engine]), "HOME": tmp, "USERPROFILE": tmp, "APPDATA": tmp,
               "LOCALAPPDATA": tmp, "XDG_CONFIG_HOME": tmp, "TMP": tmp, "TEMP": tmp}
        if engine == "claude" and _claude_login():
            # The login lives in the user's own profile, so claude must see it. Safe mode and no setting sources
            # keep the rest of that profile out: no CLAUDE.md, hooks, plugins, skills or MCP servers.
            argv = [*argv, "--safe-mode", "--setting-sources", ""]
            env = {**clean_env("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "USER", "LOGNAME",
                               "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN"), "TMP": tmp, "TEMP": tmp}
        code, text = execute(argv, Path(tmp), env, timeout, json.dumps(payload, ensure_ascii=False))
        if code:
            raise Pause("infrastructure: provider failed; check authentication, usage limit and CLI version")
        try:
            body, usage = _unpack(engine, text, Path(tmp))
            if not isinstance(body, dict) or not isinstance(usage, dict):
                raise TypeError("invalid response")
            return body, _metrics(usage)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
            raise Pause("infrastructure: invalid provider JSON or usage") from None
