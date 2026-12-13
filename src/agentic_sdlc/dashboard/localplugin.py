"""A per-project copy of the Claude Code plugin, adapted to this machine before each headless run.

- Hooks run with this Python (the one running the dashboard), not `python3`, which on Windows is often only the
  Microsoft Store placeholder; and they also watch Claude Code's PowerShell tool, the shell it uses on Windows
  without Git Bash.
- In no-git mode (git not installed, no repo, or `integrations.vcs: none`) the Development playbook and the agents
  drop every git step: coders work directly in the project folder, one task at a time, and reviewers read the
  files a coder changed instead of a diff.

The source plugin is never changed; the copy lives in .sdlc/run/plugin-local and is rebuilt for every run.
"""

import json
import os
import re
import shutil
import sys
from pathlib import Path

NO_GIT_PLAYBOOK = """

## No-git mode (this project has no git: this section overrides every git step above)

There is no git here: no branches, commits, merges, worktrees, `git log` or `git diff`. Never run `git`. The work
stays as files in this folder; people review it there and in the dashboard.

- **Every agent you dispatch:** add to its prompt: "This project has no git. Do not run git. Work in the project
  folder itself; list every file you created or changed in your reply."
- **Development, step by step:**
  1. `sdlc prepare <REQ>` still runs (it does nothing without git). Skip every branch check.
  2. Tests first, once: if `docs/dev/<REQ>/tests-written.md` does not exist, dispatch `dev-test-writer`, then
     write that file listing the test files it wrote (or "none needed"). Record them with `sdlc artifact`.
  3. **Coders run one at a time**, not in parallel: they share this folder. Take the first of `ready_tasks`,
     `sdlc task <REQ> <T> start`, dispatch one `dev-coder` (no branch name in the prompt), wait for it.
  4. Review: `sdlc task <REQ> <T> review`, then dispatch `dev-code-reviewer` with the list of files the coder
     changed (from its reply) instead of a branch; it reads those files.
  5. `APPROVE` → run the test command; if it passes, `sdlc task <REQ> <T> done` (there is nothing to merge).
     `CHANGES_REQUESTED` → `sdlc task <REQ> <T> fail -m "<reason>"`; the coder's changes stay in the folder and the
     retry fixes them in place, starting from the review's blocking findings.
  6. Then the next ready task, one at a time. Skip worktree clean-up (step 7) and every "commit ..." step.
  Steps 8 onward (`sdlc check`, verification, docs, `sdlc trace`, `sdlc handover`) run as written, minus commits.
  Pull requests need git: skip steps 12-14 and go to step 15.
- **QA and Release:** the same: skip the commit steps and `sdlc pr`; fix tasks follow the one-at-a-time loop above.
"""

WINDOWS_SHELL = """

## Shell on this machine
Claude Code's shell tool here is **PowerShell**, not Bash: wherever this playbook or an agent's instructions say
Bash, use the PowerShell tool, with the same rule: one command per call (`sdlc ...`, the project's commands), no
chaining. Tell every agent you dispatch the same.
"""

CODER_NO_GIT = """

## No-git mode
If your prompt says the project has no git: ignore the branch, worktree and commit steps (1 and 7). You work
directly in the project folder, and other coders are not running at the same time. Make your change, run the
tests, lint and type checks as described, and in your reply list every file you created or changed (instead of a
branch and commit hash).
"""

REVIEWER_NO_GIT = """

## No-git mode
If your prompt says the project has no git: there is no branch or diff. Review the files the orchestrator lists
(what the coder changed) against the task's ACs, reading the surrounding code as needed. Everything else, including
the verdict file, is the same.
"""


def _cmd_path(p: Path) -> str:
    s = str(p).replace("\\", "/")
    return f'"{s}"' if " " in s else s


def build(root: Path, source: Path, no_git: bool) -> Path:
    """Copy the plugin into the project and adapt it. Returns the copy's folder."""
    dest = root / ".sdlc" / "run" / "plugin-local"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(source, dest, ignore=shutil.ignore_patterns("evals", "__pycache__", "*.pyc"))

    hooks_file = dest / "hooks" / "hooks.json"
    if hooks_file.exists():
        py = _cmd_path(Path(sys.executable))
        data = json.loads(hooks_file.read_text(encoding="utf-8"))
        for entries in data.get("hooks", {}).values():
            for entry in entries:
                if "matcher" in entry and re.search(r"\bBash\b", entry["matcher"]):
                    entry["matcher"] = entry["matcher"].replace("Bash", "Bash|PowerShell")
                for h in entry.get("hooks", []):
                    m = re.search(r'hooks/([\w.-]+\.py)', h.get("command", ""))
                    if m:
                        h["command"] = f"{py} {_cmd_path(dest / 'hooks' / m.group(1))}"
        hooks_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    run_md = dest / "commands" / "sdlc-run.md"
    extra = (WINDOWS_SHELL if os.name == "nt" else "") + (NO_GIT_PLAYBOOK if no_git else "")
    if extra and run_md.exists():
        run_md.write_text(run_md.read_text(encoding="utf-8") + extra, encoding="utf-8")

    if no_git:
        coder = dest / "agents" / "dev-coder.md"
        if coder.exists():  # worktree isolation needs git
            text = re.sub(r"(?m)^isolation:\s*worktree\s*\n", "", coder.read_text(encoding="utf-8"))
            coder.write_text(text + CODER_NO_GIT, encoding="utf-8")
        reviewer = dest / "agents" / "dev-code-reviewer.md"
        if reviewer.exists():
            reviewer.write_text(reviewer.read_text(encoding="utf-8") + REVIEWER_NO_GIT, encoding="utf-8")
    return dest
