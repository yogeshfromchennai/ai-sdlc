"""The repository the agents push to: its git remotes, the one selected for work-item branches, and pushing.

`integrations.remote` in sdlc.config.yaml names the git remote that `sdlc pr`, the dashboard's Push button and
auto-push use (default `origin`). A person picks it on the dashboard's Home page, from the folder's remotes or by
entering a git URL (added as a remote after `git ls-remote` proves it is reachable with the user's credentials).
`integrations.auto_push: true` pushes a work item's `sdlc/<REQ>` branch whenever an agent run for it ends.
Only `sdlc/...` branches are ever pushed (gitops.push): base branches change only through reviewed PRs.
"""

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from . import config, gitops

URL_RE = re.compile(r"^(https://[\w.@:/~+-]+|ssh://[\w.@:/~+-]+|[\w.-]+@[\w.-]+:[\w./~+-]+)$")
NAME_RE = re.compile(r"^[A-Za-z0-9][\w.-]{0,40}$")


class RepoError(Exception):
    pass


def selected(cfg: dict[str, Any]) -> str:
    return (cfg.get("integrations") or {}).get("remote") or "origin"


def auto_push(cfg: dict[str, Any]) -> bool:
    return bool((cfg.get("integrations") or {}).get("auto_push"))


def auto_pr(cfg: dict[str, Any]) -> bool:
    return bool((cfg.get("integrations") or {}).get("auto_pr"))


def auto_merge(cfg: dict[str, Any]) -> bool:
    return bool((cfg.get("integrations") or {}).get("auto_merge"))


def _safe_url(url: str) -> str:
    """Never show credentials embedded in a URL (https://user:token@host/...)."""
    return re.sub(r"^(https?://)[^/@]+@", r"\1", url)


def remotes(root: Path) -> list[dict[str, str]]:
    if not gitops.available(root):
        return []
    out = []
    for name in gitops.git(root, "remote").split():
        url = gitops.git(root, "remote", "get-url", "--push", name, check=False).strip()
        out.append({"name": name, "url": _safe_url(url)})
    return out


def info(root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    has_git = gitops.available(root)
    branch = gitops.git(root, "rev-parse", "--abbrev-ref", "HEAD", check=False).strip() if has_git else None
    rs = remotes(root)
    sel = selected(cfg)
    return {"root": str(root), "git": has_git, "branch": branch, "remotes": rs, "remote": sel,
            "push_url": next((r["url"] for r in rs if r["name"] == sel), None),
            "remote_missing": has_git and sel not in {r["name"] for r in rs},
            "auto_push": auto_push(cfg), "auto_pr": auto_pr(cfg), "auto_merge": auto_merge(cfg)}


def _name_for(url: str, taken: set[str]) -> str:
    """owner-repo from the URL, made unique among the folder's remotes."""
    parts = [p for p in re.split(r"[/:]", url.removesuffix(".git")) if p][-2:]
    base = re.sub(r"[^\w.-]", "-", "-".join(parts)).strip("-.")[:40] or "push"
    name, n = base, 2
    while name in taken:
        name, n = f"{base}-{n}", n + 1
    return name


def check_reachable(root: Path, url: str) -> None:
    """`git ls-remote` with the user's own git credentials (credential manager); no prompt in a terminal."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        r = subprocess.run(["git", "ls-remote", "--heads", url], cwd=root, capture_output=True, text=True,
                           timeout=60, env=env)
    except subprocess.TimeoutExpired as e:
        raise RepoError(f"{_safe_url(url)} did not answer within 60 s") from e
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).strip().splitlines()
        raise RepoError(f"Cannot reach {_safe_url(url)}: {msg[-1] if msg else 'git ls-remote failed'}. "
                        "Check the URL and that your git credentials can access it.")


def select(root: Path, remote: str | None = None, url: str | None = None, name: str | None = None,
           auto: bool | None = None, pr: bool | None = None, merge: bool | None = None) -> dict[str, Any]:
    """Make `remote` (an existing one) or `url` (added as a remote, or reused if already one) the push target."""
    from .settings import _raw  # the raw config, without org policy applied, as settings.save writes it

    if not gitops.available(root):
        raise RepoError("This folder is not a git repository")
    rs = {r["name"]: r["url"] for r in remotes(root)}
    if url:
        url = url.strip()
        if not URL_RE.match(url) or re.match(r"^https?://[^/@]+@", url):
            raise RepoError("Enter a git URL like https://github.com/owner/repo.git or git@github.com:owner/repo.git "
                            "(no username or token in it)")
        same = next((n for n, u in rs.items() if u.rstrip("/").removesuffix(".git") == url.rstrip("/").removesuffix(".git")), None)
        if same:
            remote = same
        else:
            if name and not NAME_RE.match(name):
                raise RepoError("Remote name: letters, digits, '.', '_' or '-'")
            if name and name in rs:
                raise RepoError(f"A remote named '{name}' already exists ({rs[name]})")
            check_reachable(root, url)
            remote = name or _name_for(url, set(rs))
            gitops.git(root, "remote", "add", remote, url)
    if remote is not None and remote not in rs and not url:
        raise RepoError(f"No git remote '{remote}' in this folder")
    raw = _raw(root)
    integ = raw.setdefault("integrations", {})
    if remote is not None:
        integ["remote"] = remote
    if auto is not None:
        integ["auto_push"] = bool(auto)
    if pr is not None:
        integ["auto_pr"] = bool(pr)
    if merge is not None:
        integ["auto_merge"] = bool(merge)
    try:
        config.validate(raw)
    except config.ConfigError as e:
        raise RepoError(str(e)) from e
    config.write(root, raw)
    return info(root, config.load(root))


def branch_status(root: Path, cfg: dict[str, Any], req: str) -> dict[str, Any] | None:
    """The work item's branch: commits not on the selected remote yet. None when there is no such branch."""
    if not gitops.available(root):
        return None
    branch = f"sdlc/{req}"
    if not gitops.git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False).strip():
        return None
    remote = selected(cfg)
    tracked = gitops.git(root, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{branch}", check=False).strip()
    if tracked:
        ahead = int(gitops.git(root, "rev-list", "--count", f"{remote}/{branch}..{branch}", check=False).strip() or 0)
    else:  # never pushed: everything not on any remote-tracking branch of that remote
        out = gitops.git(root, "rev-list", "--count", branch, "--not", f"--remotes={remote}", check=False).strip()
        ahead = int(out or 0)
    return {"branch": branch, "remote": remote, "on_remote": bool(tracked), "ahead": ahead,
            "head": gitops.git(root, "rev-parse", "--short", branch, check=False).strip()}


def push(root: Path, cfg: dict[str, Any], req: str) -> dict[str, Any]:
    remote = selected(cfg)
    from . import blockers
    if blockers.pending_force_push(root, req):  # commit titles were rewritten here: finish replacing the branch
        try:
            out = blockers.finish_force_push(root, req)
        except Exception as e:
            raise gitops.GitError(str(e)) from e
        return {"branch": f"sdlc/{req}", "remote": remote, "head": out["head"], "forced": True}
    head = gitops.push(root, f"sdlc/{req}", remote)
    return {"branch": f"sdlc/{req}", "remote": remote, "head": head}


# ---- Pull requests: opened like `sdlc pr`, merged only when GitHub reports no conflicts ----

def open_pr(root: Path, req: str) -> dict[str, Any]:
    """Commit the evidence, push sdlc/<REQ> and open or update its PR: the same steps as `sdlc pr <REQ>`."""
    import json
    import sys
    r = subprocess.run([sys.executable, "-m", "agentic_sdlc.cli", "pr", req], cwd=root, capture_output=True,
                       text=True, timeout=300, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "PYTHONUTF8": "1"})
    if r.returncode != 0:
        raise RepoError((r.stderr or r.stdout).strip().splitlines()[-1][:400] if (r.stderr or r.stdout).strip()
                        else f"sdlc pr {req} failed")
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"output": r.stdout.strip()[-400:]}


def pr_status(root: Path, number: int) -> dict[str, Any]:
    """What GitHub says about the PR now: open, draft, and whether it merges without conflicts."""
    import json
    from . import github
    try:
        d = json.loads(github.gh(root, "pr", "view", str(number), "--json",
                                 "state,isDraft,mergeable,mergeStateStatus,url,mergedAt") or "{}")
    except github.GitHubError as e:
        raise RepoError(str(e)) from e
    conflicts = d.get("mergeable") == "CONFLICTING"
    return {"state": d.get("state"), "draft": d.get("isDraft"), "mergeable": d.get("mergeable"),
            "merge_state": d.get("mergeStateStatus"), "merged_at": d.get("mergedAt"), "url": d.get("url"),
            "conflicts": conflicts, "can_merge": d.get("state") == "OPEN" and d.get("mergeable") == "MERGEABLE"}


def merge_pr(root: Path, req: str) -> dict[str, Any]:
    """Merge the work item's PR, only when it is open and GitHub reports no conflicts. A draft is marked ready
    first. Branch protection (required reviews or checks) still applies: GitHub refuses the merge if unmet."""
    from . import github, state
    pr = state.load(root, req).get("pr")
    if not pr:
        raise RepoError(f"{req} has no pull request yet")
    st = pr_status(root, pr["number"])
    if st["state"] == "MERGED":
        return {**st, "number": pr["number"], "already": True}
    if st["conflicts"]:
        raise RepoError(f"PR #{pr['number']} has merge conflicts with the base branch: resolve them first")
    if not st["can_merge"]:
        raise RepoError(f"PR #{pr['number']} cannot be merged yet (GitHub says {st['mergeable']}, "
                        f"{st['merge_state']}); try again in a minute")
    try:
        if st["draft"]:
            github.gh(root, "pr", "ready", str(pr["number"]))
        github.gh(root, "pr", "merge", str(pr["number"]), "--merge")
    except github.GitHubError as e:
        raise RepoError(str(e)) from e
    return {**pr_status(root, pr["number"]), "number": pr["number"], "already": False}
