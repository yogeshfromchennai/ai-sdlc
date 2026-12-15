"""No live providers, remotes, tickets or deployments. All repos and programs are fixtures."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from agentic_sdlc import autonomous, config, loop_agents, state
from agentic_sdlc.cli import main

REQ = "REQ-001"
FAKE = r'''
import json, os, sys, time
from pathlib import Path
mode, log = sys.argv[1:3]
request = json.load(sys.stdin)
ctx = request["context"]
assert "UNRELATED_SECRET" not in os.environ and not Path(".git").exists()
assert "## Decisions" in ctx["documents"]["specs/REQ-001.md"]
assert "app.py" in ctx["files"]
with open(log, "a") as f:
    print(json.dumps([request["role"], ctx["attempt"], os.getpid(), request.get("previous"),
                      request.get("revision"), ctx.get("graph")]), file=f)
if mode == "sleep":
    time.sleep(30)
if mode == "offline":
    sys.exit(9)
if request["role"] == "dev-coder":
    value = 0 if mode == "stuck" or (mode == "retry" and ctx["attempt"] == 1) else 1
    if mode == "retry" and ctx["attempt"] > 1:
        assert request["previous"]["kind"] == "test"
        assert "AssertionError" in request["previous"]["locations"]
        assert "different" in request["strategy"]
    if mode == "reject" and ctx["attempt"] > 1:
        assert request["previous"]["issue"] == "boundary"
    if ctx["task"] != "T1":
        value = 2
    result = {"files": {"app.py": f"VALUE = {value}\n"}}
    if mode == "unchanged":
        result = {"files": ctx["files"]}
    if mode == "policy":
        result = {"files": {"sdlc.config.yaml": "overwrite"}}
    if mode == "scope":
        result = {"verdict": "ESCALATE"}
else:
    assert "previous" not in request
    assert request["candidate"]["app.py"].startswith("VALUE = ")
    result = {"revision": request["revision"], "verdict": "APPROVE", "covered": ctx["acceptance"]}
    if mode == "stale":
        result.update(revision="0"*40)
    if mode == "incomplete":
        result.update(covered=[])
    if mode == "reject" and ctx["attempt"] == 1:
        result.update(verdict="CHANGES_REQUESTED", issue="boundary", file="app.py", line=1)
print(json.dumps({"result": result, "usage": {} if mode == "missing" else {"tokens": 7, "cost_usd": 0.01}}))
'''


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True, stderr=subprocess.PIPE).strip()


def engine(monkeypatch, root, mode):
    argv = [sys.executable, str(root.parent / "fake provider.py"), mode, str(root.parent / "calls")]
    monkeypatch.setenv("SDLC_LOOP_GENERIC_ARGV", json.dumps(argv))


def calls(root):
    return [json.loads(line) for line in (root.parent / "calls").read_text().splitlines()]


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    root = tmp_path / "project with spaces"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("SDLC_LOOP_TRUSTED_CHECKS", "1")
    monkeypatch.setenv("UNRELATED_SECRET", "DO_NOT_FORWARD")
    (tmp_path / "fake provider.py").write_text(FAKE)
    engine(monkeypatch, root, "pass")
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "Example")
    git(root, "config", "user.email", "person@example.invalid")
    git(root, "config", "core.hooksPath", str(tmp_path / "no-hooks"))
    git(root, "config", "commit.gpgSign", "false")
    opts = {"enabled": True, "engine": {"primary": "generic", "reviewer": "generic"},
            "files": {"REQ-001/T1": ["app.py"], "REQ-001/fix": ["app.py"]}}
    answers = {"project": {"name": "demo"}, "autonomous_loop": opts,
               "stages": {"development": {"tdd": False, "max_attempts": 3}},
               "stack": {"commands": {"test": "python -B check.py"}}}
    src = tmp_path / "a.json"
    src.write_text(json.dumps(answers))
    assert main(["init", "--answers", str(src)]) == 0
    (root / "app.py").write_text("VALUE = -1\n")
    (root / "check.py").write_text("from app import VALUE\nassert VALUE > 0, 'private test details'\n")
    git(root, "add", "--", ".")
    git(root, "commit", "-qm", "base fixture")
    assert main(["new", "Positive value", "--type", "task"]) == 0
    (root / "specs" / f"{REQ}.md").write_text("## Decisions\nKeep integers.\nAC-1: Value is positive.\n")
    assert main(["start", REQ]) == 0
    assert main(["prepare", REQ]) == 0
    capsys.readouterr()
    return root


def checkpoint(root):
    return root / ".sdlc" / "run" / "loop" / "REQ-001-0.json"


def test_real_cli_red_retry_review_handoff_and_human_gate(repo, monkeypatch, capsys):
    engine(monkeypatch, repo, "retry")
    queries = []

    def lookup(root, verb, query, timeout, env):
        assert root == repo and verb == "resolve" and timeout > 0
        assert "UNRELATED_SECRET" not in env
        queries.append(query)
        return {"match": len(queries)}

    monkeypatch.setattr(autonomous.codegraph, "_potpie", lookup)
    cfg = config.load(repo)
    cfg["integrations"]["code_graph"] = {"tool": "potpie"}
    config.write(repo, cfg)
    git(repo, "add", "--", "sdlc.config.yaml")
    git(repo, "commit", "-qm", "REQ-001: graph fixture")
    assert state.next_action(repo, cfg, REQ)["autonomous_loop"]
    assert main(["loop", REQ]) == 0
    reply = json.loads(capsys.readouterr().out)
    assert reply["action"] == "handoff" and reply["revision"] == git(repo, "rev-parse", "HEAD")
    entries = calls(repo)
    assert len(queries) == 2 and queries[0] != queries[1] and entries[0][-1] != entries[1][-1]
    assert [c[0] for c in entries] == ["dev-coder", "dev-coder", "dev-code-reviewer"]
    assert len({c[2] for c in entries}) == 3 and entries[-1][4] == reply["revision"]
    assert reply["usage"]["tokens"] == 21
    assert "private test details" not in checkpoint(repo).read_text()
    item = state.load(repo, REQ)
    assert [a["action"] for a in item["tasks"][0]["log"]] == ["start", "fail", "start", "review", "done"]
    assert item["checks"]["passed"] and item["merges"] == item["checks"]["merges"] == 1
    assert (repo / ".sdlc/reviews/REQ-001-T1.md").read_text().startswith("Verdict: APPROVE")
    assert main(["loop", REQ]) == 0 and calls(repo) == entries
    assert main(["handover", REQ]) == 0 and main(["trace", REQ]) == 0
    assert main(["complete", REQ, "-m", "fixture handoff"]) == 0
    assert state.next_action(repo, cfg, REQ)["action"] == "await_gate"
    assert main(["loop", REQ]) == 1 and calls(repo) == entries
    assert git(repo, "show", "main:app.py") == "VALUE = -1"


def test_review_rejection_and_followup_fix(repo, monkeypatch):
    engine(monkeypatch, repo, "reject")
    assert main(["loop", REQ]) == 0
    assert calls(repo)[2][3]["issue"] == "boundary"
    assert state.load(repo, REQ)["merges"] == 1
    git(repo, "add", "--", ".sdlc/reviews/REQ-001-T1.md", "docs/dev/REQ-001/checks.md")
    git(repo, "commit", "-qm", "REQ-001: review evidence")
    assert main(["fix", REQ, "adjust value", "--covers", "AC-1"]) == 0
    engine(monkeypatch, repo, "pass")
    assert main(["loop", REQ]) == 0
    item = state.load(repo, REQ)
    assert item["merges"] == 2 and item["tasks"][1]["status"] == "done"
    assert git(repo, "show", "HEAD:app.py") == "VALUE = 2"


@pytest.mark.parametrize("mode", ["stuck", "unchanged"])
def test_repeated_failure_is_sticky_and_lessons_are_only_suggestions(repo, monkeypatch, mode):
    engine(monkeypatch, repo, mode)
    before = git(repo, "rev-parse", "HEAD")
    assert main(["loop", REQ]) == 1
    assert main(["loop", REQ]) == 1
    assert len(calls(repo)) == 2 and state.load(repo, REQ)["tasks"][0]["attempts"] == 2
    assert "loop_suggestion" in (repo / ".sdlc/events.jsonl").read_text()
    assert git(repo, "rev-parse", "HEAD") == before and git(repo, "status", "--porcelain") == ""


@pytest.mark.parametrize("mode,reason", [("missing", "missing usage"), ("stale", "stale revision"),
                                         ("incomplete", "acceptance"), ("policy", "scope"),
                                         ("scope", "human approval"), ("offline", "provider failed")])
def test_untrusted_or_unavailable_provider_cannot_complete(repo, monkeypatch, mode, reason):
    engine(monkeypatch, repo, mode)
    cfg = config.load(repo)
    cfg["autonomous_loop"]["limits"] = {"max_tokens": 100}
    before = git(repo, "rev-parse", "HEAD")
    result = autonomous.run(repo, cfg, REQ)
    assert result["action"] == "human_needed" and reason in result["reason"]
    assert git(repo, "rev-parse", "HEAD") == before and not state.load(repo, REQ).get("merges")
    if mode == "scope":
        engine(monkeypatch, repo, "pass")
        assert reason in autonomous.run(repo, cfg, REQ)["reason"] and len(calls(repo)) == 1


def test_timeout_and_restart_of_infrastructure_attempt(repo, monkeypatch):
    engine(monkeypatch, repo, "sleep")
    cfg = config.load(repo)
    cfg["autonomous_loop"]["limits"] = {"timeout_seconds": 1}
    assert "timeout" in autonomous.run(repo, cfg, REQ)["reason"]
    assert state.load(repo, REQ)["tasks"][0]["status"] == "running"
    engine(monkeypatch, repo, "pass")
    assert main(["loop", REQ]) == 0
    assert state.load(repo, REQ)["tasks"][0]["attempts"] == 1
    assert json.loads(checkpoint(repo).read_text())["iterations"] == 2


@pytest.mark.parametrize("after", [False, True])
def test_resume_exact_verified_revision_without_second_done(repo, monkeypatch, after):
    update = state.update_task

    def interrupt(*args, **kwargs):
        if args[4] == "done":
            if after:
                update(*args, **kwargs)
            raise KeyboardInterrupt
        return update(*args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(state, "update_task", interrupt)
        with pytest.raises(KeyboardInterrupt):
            main(["loop", REQ])
    tip = git(repo, "rev-parse", "HEAD")
    assert main(["loop", REQ]) == 0
    assert git(repo, "rev-parse", "HEAD") == tip
    assert state.load(repo, REQ)["merges"] == 1 and len(calls(repo)) == 2


def test_opt_in_guards_and_deadline(repo, monkeypatch):
    cfg = config.load(repo)
    cfg["autonomous_loop"]["enabled"] = False
    assert "autonomous_loop" not in state.next_action(repo, cfg, REQ)
    with pytest.raises(state.StateError):
        autonomous.run(repo, cfg, REQ)
    cfg["autonomous_loop"]["enabled"] = True
    test = cfg["stack"]["commands"].pop("test")
    assert "deterministic tests" in autonomous.run(repo, cfg, REQ)["reason"]
    cfg["stack"]["commands"]["test"] = test
    cfg["autonomous_loop"]["limits"] = {"max_run_minutes": 0.00000001}
    assert "deadline" in autonomous.run(repo, cfg, REQ)["reason"]
    monkeypatch.delenv("SDLC_LOOP_TRUSTED_CHECKS")
    assert main(["loop", REQ]) == 1
    assert not (repo.parent / "calls").exists()


def test_config_and_provider_envelopes(tmp_path):
    for opts in ({"enabled": "yes"}, {"limits": {"max_attempts": 0}}, {"engine": {"primary": "unknown"}}):
        with pytest.raises(config.ConfigError):
            config.build_config({"autonomous_loop": opts})
    for name, data in {
        "copilot": '{}', "claude": '{"result":"{}"}', "gemini": '{"response":"{}"}',
        "codex": '{"type":"item.completed","item":{"type":"agent_message","text":"{}"}}\n'
                 '{"type":"turn.completed"}', "generic": '{"result":{}}'
    }.items():
        assert loop_agents._unpack(name, data, tmp_path)[0] == {}
        assert not set(loop_agents.ENGINES[name]) & {"--yolo", "--allow-all-tools", "--full-auto"}


def test_pr_feedback_checks_exact_head_and_caps_distinct_rounds(repo, monkeypatch):
    cfg = config.load(repo)
    cfg["integrations"]["pull_requests"] = True
    cfg["autonomous_loop"]["limits"] = {"max_pr_rounds": 1}
    loop = autonomous.Loop(repo, cfg, REQ, repo.parent / "ci.json")
    head = git(repo, "rev-parse", "HEAD")
    item = {"pr": {"number": 99, "head": git(repo, "rev-parse", "--short", "HEAD")}}
    data = {"headRefOid": "different", "state": "OPEN",
            "statusCheckRollup": [{"name": "build", "conclusion": "FAILURE"}]}

    def gh(argv, cwd, env, timeout):
        assert argv[:4] == ["gh", "pr", "view", "99"]
        return 0, json.dumps(data)

    monkeypatch.setattr(autonomous, "execute", gh)
    with pytest.raises(loop_agents.Pause, match="remote head"):
        loop.pr_feedback(item)
    data["headRefOid"] = head
    assert loop.pr_feedback(item)["action"] == "ci_findings"
    assert loop.pr_feedback(item)["checks"] == ["build"] and loop.memory["pr"] == [head]
    data["statusCheckRollup"] = [{"name": "build", "status": "IN_PROGRESS"}]
    assert loop.pr_feedback(item)["action"] == "waiting"
    data["statusCheckRollup"] = [{"context": "Agentic SDLC / QA", "state": "PENDING"}]
    assert loop.pr_feedback(item)["action"] == "review_feedback"
    git(repo, "commit", "--allow-empty", "-qm", "REQ-001: follow up")
    data["headRefOid"] = git(repo, "rev-parse", "HEAD")
    item["pr"]["head"] = git(repo, "rev-parse", "--short", "HEAD")
    data["statusCheckRollup"] = [{"name": "build", "conclusion": "FAILURE"}]
    with pytest.raises(loop_agents.Pause, match="limit"):
        loop.pr_feedback(item)


def test_scope_branch_and_usage_fail_closed(repo, monkeypatch):
    cfg = config.load(repo)
    opts = cfg["autonomous_loop"]
    opts["files"][f"{REQ}/T1"] = ["../outside"]
    assert "scope" in autonomous.run(repo, cfg, REQ)["reason"]
    opts["files"][f"{REQ}/T1"] = ["app.py"]
    (repo / "unrelated").write_text("important")
    assert "clean tree" in autonomous.run(repo, cfg, REQ)["reason"]
    (repo / "unrelated").unlink()
    opts["limits"] = {"max_cost_usd": 0.01}
    assert "usage limit" in autonomous.run(repo, cfg, REQ)["reason"]
    assert "usage limit" in autonomous.run(repo, cfg, REQ)["reason"]
    assert len(calls(repo)) == 1 and git(repo, "show", "HEAD:app.py") == "VALUE = -1"


def test_deadline_and_iteration_budget_are_persistent(repo, monkeypatch):
    cfg = config.load(repo)
    cfg["autonomous_loop"]["limits"] = {"max_iterations": 1}
    engine(monkeypatch, repo, "retry")
    assert "iteration limit" in autonomous.run(repo, cfg, REQ)["reason"]
    assert "iteration limit" in autonomous.run(repo, cfg, REQ)["reason"]
    data = json.loads(checkpoint(repo).read_text())
    data["tasks"]["T1"]["expires"] = 0
    checkpoint(repo).write_text(json.dumps(data))
    assert "deadline" in autonomous.run(repo, cfg, REQ)["reason"]
    assert len(calls(repo)) == 1


def test_tdd_requires_exact_item_and_subject_on_the_work_branch(repo):
    cfg = config.load(repo)
    cfg["stages"]["development"]["tdd"] = True
    git(repo, "commit", "--allow-empty", "-qm", "REQ-002: failing tests for acceptance criteria")
    git(repo, "commit", "--allow-empty", "-qm", "REQ-001: failing tests for acceptance criteria NOT RUN")
    assert "test-writer" in autonomous.run(repo, cfg, REQ)["reason"]
    git(repo, "switch", "-qc", "sdlc/REQ-001-T1")
    git(repo, "commit", "--allow-empty", "-qm", "REQ-001: failing tests for acceptance criteria")
    assert "test-writer" in autonomous.run(repo, cfg, REQ)["reason"]
    cfg["stages"]["development"]["tdd"] = False
    assert "exact work-item branch" in autonomous.run(repo, cfg, REQ)["reason"]
    assert not (repo.parent / "calls").exists()
