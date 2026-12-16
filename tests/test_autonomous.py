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
    journal = autonomous.events.read(repo, req=REQ)
    manifests = [e["context_manifest"] for e in journal if e["event"] == "loop_dispatch"]
    assert len(manifests) == 3 and manifests[1]["previous"] and manifests[0]["graph"]
    assert manifests[-1]["candidate"] == ["app.py"] and "VALUE =" not in json.dumps(manifests)
    measured = [e for e in journal if e["event"] == "loop_usage"]
    assert len(measured) == 3 and all(r["tokens"] == 7 and r["elapsed_seconds"] >= 0 for r in measured)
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


def make_loop(repo, **development):
    cfg = config.load(repo)
    cfg["autonomous_loop"]["files"] = {}
    cfg["stages"]["development"].update(development)
    return autonomous.Loop(repo, cfg, REQ, repo.parent / "scope.json")


def add(repo, *paths):
    for p in paths:
        (repo / p).parent.mkdir(parents=True, exist_ok=True)
        (repo / p).write_text("x = 1\n")
    git(repo, "add", "--", *paths)


def scope_of(loop, files, area="backend", others=()):
    loop.task = "T1"
    loop.memory["tasks"]["T1"] = {"expires": loop.memory["expires"]}
    task = {"id": "T1", "files": files, "area": area}
    return loop.scope(task, {"tasks": [task, *({"id": f"T{n}", "files": f} for n, f in enumerate(others, 2))]})


def test_scope_comes_from_the_plan(repo):
    loop = make_loop(repo, tdd=True)
    add(repo, "svc/src/main/A.java", "svc/src/main/user/Credentials.java", "svc/src/test/ATest.java")
    got = scope_of(loop, ["svc/src/main/A.java", "svc/src/main/user/", "svc/src/test/"])
    assert got["files"] == ["svc/src/main/A.java", "svc/src/main/user/Credentials.java"]
    assert got["folders"] == ["svc/src/main/user"] and got["tests"] == ["svc/src/test"]
    assert loop.tests(got["tests"]) == {"svc/src/test/ATest.java": "x = 1\n"}
    for files in (["pom.xml", "svc/src/main/A.java"], ["svc/src/test/"], ["docs/runbook.md"], ["svc/.env.example"]):
        assert scope_of(loop, files) is None  # for the specialists
    assert scope_of(loop, [], "fix", [["svc/src/main/A.java", "pom.xml"], ["svc/src/test/"]])["files"] == [
        "svc/src/main/A.java"]
    for files in (["../outside.py"], ["C:/x.py"], ["/etc/x.py"], []):
        with pytest.raises(loop_agents.Pause, match="scope"):
            scope_of(loop, files)
    assert scope_of(make_loop(repo, tdd=False), ["svc/src/main/A.java", "svc/src/test/"]) is None  # nobody wrote them


@pytest.mark.parametrize("path,ok", [("pkg/new.py", True), ("pkg/test_new.py", False), ("pkg/../app.py", False),
                                     ("pkg/.env", False), ("other/new.py", False), ("pkg/db.secret", False)])
def test_new_files_only_inside_an_approved_folder(repo, monkeypatch, path, ok):
    loop = make_loop(repo)
    ctx = {"files": {}, "new_files_allowed_under": ["pkg"], "acceptance": ["AC-1"], "attempt": 1}
    loop.task = "T1"
    loop.memory["tasks"]["T1"] = {"expires": loop.memory["expires"]}
    monkeypatch.setattr(loop, "ask", lambda role, payload: {"files": {path: "VALUE = 1\n"}})
    monkeypatch.setattr(loop, "check", lambda wt: {"results": [{"name": "test", "command": "t", "status": "failed",
                                                              "output": "AssertionError"}]})
    if ok:
        assert loop.proposal({}, {}, ctx, git(repo, "rev-parse", "HEAD"))[1]["kind"] == "test"
    else:
        with pytest.raises(loop_agents.Pause, match="out-of-scope"):
            loop.proposal({}, {}, ctx, git(repo, "rev-parse", "HEAD"))


def test_specialists_take_a_task_the_loop_cannot_edit_then_it_hands_off(repo, capsys):
    cfg = config.load(repo)
    cfg["autonomous_loop"]["files"] = {}
    item = state.load(repo, REQ)
    path = repo / ".sdlc/state/REQ-001.json"
    item["tasks"][0]["files"] = ["pyproject.toml"]
    path.write_text(json.dumps(item))
    git(repo, "add", "-f", "--", str(path))
    if git(repo, "status", "--porcelain"):
        git(repo, "commit", "-qm", "REQ-001: plan")
    reply = autonomous.run(repo, cfg, REQ)
    assert reply["action"] == "specialist_task" and reply["task"] == "T1"
    assert state.load(repo, REQ)["tasks"][0]["attempts"] == 0 and not (repo.parent / "calls").exists()
    for step in ("start", "review", "done"):
        state.update_task(repo, REQ, cfg, "T1", step)
    if git(repo, "status", "--porcelain"):
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "REQ-001: specialist task")
    reply = autonomous.run(repo, cfg, REQ)
    assert reply["action"] == "handoff" and "sdlc check" in reply["next"]


def test_secret_filter_reads_login_code_but_stops_real_secrets():
    for text in ("String token = jwtService.issue(user);", "Authorization: Bearer <token>", "token: the signed JWT",
                 "private final String password;", "refresh_token=rotated on every use", 'secret = "${JWT_SECRET}"',
                 "POST /login returns {token: string, expiresIn: 900}"):
        assert not autonomous._sensitive(text), text
    fake = "q8Zr2Lk9Vx4Tn7Bw1Yc6"
    for text in (f"token = {fake}", f"password: '{fake}'", f"Authorization: Bearer {fake}", f"redis://app:{fake}@db:6379",
                 "-----BEGIN PRIVATE KEY-----", f"eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.{fake}"):
        assert autonomous._sensitive(text), text


def test_checks_allow_a_production_build_but_not_a_deployment(repo, monkeypatch):
    loop = make_loop(repo)
    loop.cfg["stack"]["commands"] = {"test": "x"}
    monkeypatch.setattr(autonomous, "execute", lambda *a, **k: (0, ""))
    for cmd, ok in (("npx ng build --configuration production", True), ("npm run deploy", False), ("x --prod", False),
                    ("x && y", False), ("helm upgrade production", False)):
        loop.cfg["stack"]["commands"]["test"] = cmd
        if ok:
            assert loop.check(repo)["results"][0]["status"] == "passed"
        else:
            with pytest.raises(loop_agents.Pause):
                loop.check(repo)


def test_dependencies_are_installed_in_the_fresh_checkout(repo):
    (repo / "install.py").write_text("open('installed', 'w').close(); open('app.py', 'a').write('# touched')\n")
    (repo / "check.py").write_text("import os\nfrom app import VALUE\nassert VALUE > 0 and os.path.exists('installed')\n")
    (repo / ".gitignore").open("a").write("\ninstalled\n")
    cfg = config.load(repo)
    cfg["stack"]["commands"]["install"] = "python -B install.py"
    config.write(repo, cfg)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "REQ-001: install step")
    assert main(["loop", REQ]) == 0
    assert git(repo, "show", "HEAD:app.py") == "VALUE = 1" and not (repo / "installed").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe")
def test_windows_scripts_run_for_checks_only_and_are_stopped_with_their_children(tmp_path):
    import time

    (tmp_path / "wrap.cmd").write_text("@echo off\r\necho got %1\r\n")
    argv = loop_agents.split_command(r'.\wrap.cmd "a b"')
    assert argv == [r".\wrap.cmd", "a b"]
    code, out = loop_agents.execute(argv, tmp_path, loop_agents.tool_env(), 20, scripts=True)
    assert code == 0 and "a b" in out
    with pytest.raises(loop_agents.Pause, match="native"):
        loop_agents.execute(argv, tmp_path, loop_agents.tool_env(), 20)
    with pytest.raises(loop_agents.Pause, match="shell characters"):
        loop_agents.execute([r".\wrap.cmd", "a&calc"], tmp_path, loop_agents.tool_env(), 20, scripts=True)
    (tmp_path / "child.py").write_text("import time\nwhile True:\n open('beat','a').write('.')\n time.sleep(.1)\n")
    (tmp_path / "slow.cmd").write_text(f'@"{sys.executable}" child.py\r\n')
    with pytest.raises(loop_agents.Pause, match="timeout"):
        loop_agents.execute([r".\slow.cmd"], tmp_path, loop_agents.tool_env(), 3, scripts=True)
    size = (tmp_path / "beat").stat().st_size
    time.sleep(1)
    assert size and (tmp_path / "beat").stat().st_size == size


def test_claude_uses_the_login_without_a_key_and_an_isolated_home_with_one(monkeypatch):
    seen = {}

    def fake(argv, cwd, env, timeout, data):
        seen.update(argv=argv, env=env, cwd=str(cwd))
        return 0, json.dumps({"result": '```json\n{"files": {}}\n```', "total_cost_usd": 0.02})

    monkeypatch.setattr(loop_agents, "execute", fake)
    monkeypatch.setenv("USERPROFILE", "real-home")
    monkeypatch.delenv("SDLC_RUN_AUTH", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert loop_agents.invoke("claude", {}, 5, None, "sonnet") == ({"files": {}}, {"cost_usd": 0.02})
    assert seen["env"]["USERPROFILE"] == "real-home" and "--safe-mode" in seen["argv"]
    assert seen["argv"][seen["argv"].index("--tools") + 1] == "" and "sonnet" in seen["argv"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    loop_agents.invoke("claude", {}, 5, None)
    assert seen["env"]["USERPROFILE"] == seen["cwd"] and seen["env"]["ANTHROPIC_API_KEY"] == "fixture"
    monkeypatch.setenv("SDLC_RUN_AUTH", "login")
    loop_agents.invoke("claude", {}, 5, None)
    assert "ANTHROPIC_API_KEY" not in seen["env"] and seen["env"]["USERPROFILE"] == "real-home"


def test_potpie_gets_its_own_settings(repo, monkeypatch):
    monkeypatch.setenv("CONTEXT_ENGINE_NEO4J_URI", "bolt://fixture")
    seen = {}
    monkeypatch.setattr(autonomous.codegraph, "_potpie", lambda *a, timeout, env: seen.update(env) or {"ok": 1})
    cfg = config.load(repo)
    cfg["integrations"]["code_graph"] = {"tool": "potpie"}
    assert autonomous.run(repo, cfg, REQ)["action"] == "handoff"
    assert seen["CONTEXT_ENGINE_NEO4J_URI"] == "bolt://fixture" and "UNRELATED_SECRET" not in seen


def test_loop_cost_counts_for_the_item_and_next_says_how_long_it_may_run(repo):
    from agentic_sdlc import effort, events

    assert main(["loop", REQ]) == 0
    cfg = config.load(repo)
    assert effort.ai(events.read(repo), cfg, set(), events.now())[REQ]["cost_usd"] == 0.02
    cfg["autonomous_loop"]["limits"] = {"max_run_minutes": 10}
    nxt = state.next_action(repo, cfg, REQ)
    assert nxt["action"] != "run_stage" or nxt["autonomous_loop_timeout_ms"] == 900_000


def test_long_check_output_keeps_its_end_but_a_provider_may_not_flood(tmp_path):
    argv = [sys.executable, "-c", "print('x' * 3_000_000); print('the failure')"]
    _, out = loop_agents.execute(argv, tmp_path, loop_agents.tool_env(), 30, diagnostics=True)
    assert len(out) <= 2_000_000 and out.rstrip().endswith("the failure")
    with pytest.raises(loop_agents.Pause, match="excessive"):
        loop_agents.execute(argv, tmp_path, loop_agents.tool_env(), 30)
