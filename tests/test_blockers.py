import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentic_sdlc import blockers, config, human, state
from agentic_sdlc.cli import new_work
from agentic_sdlc.dashboard.server import create_app
from agentic_sdlc.cli import main


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=root, capture_output=True, text=True,
                          check=True).stdout


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Like the sample project: main, an earlier item's branch checked out, setup changes not committed."""
    monkeypatch.chdir(tmp_path)
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "T")
    (tmp_path / "app.py").write_text("print('hi')\n")
    (tmp_path / "a.json").write_text(json.dumps({"project": {"name": "demo", "type": "new"}}))
    main(["init", "--answers", "a.json"])
    (tmp_path / "a.json").unlink()
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "init")
    git(tmp_path, "checkout", "-q", "-b", "sdlc/REQ-001")
    (tmp_path / "app.py").write_text("print('REQ-001 work')\n")
    git(tmp_path, "commit", "-qam", "REQ-001 work")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "staging.sh").write_text("#!/bin/sh\n")
    (tmp_path / ".gitignore").write_text(".staging/\n")
    return tmp_path


def test_blockers_found_fixed_from_the_dashboard(repo: Path) -> None:
    c = config.load(repo)
    state.new_item(repo, c, "Record and list expenses")  # REQ-001, whose branch is checked out
    req = new_work(repo, c, "Upgrade FastAPI", "task", [], "Upgrade FastAPI to the latest version")["req"]
    codes = [b["code"] for b in blockers.find(repo, c, req)]
    assert codes == ["spec", "other_branch"]  # the files on sdlc/REQ-001 are REQ-001's, not setup files
    spec = blockers.find(repo, c, req)[0]
    assert spec["sections"] == ["What and why", "Done when"]
    other = blockers.find(repo, c, req)[1]
    assert other["target"] == "main" and {"scripts/staging.sh", ".gitignore"} <= set(other["files"])
    assert "commit them on sdlc/REQ-001 first" in other["detail"]

    client = TestClient(create_app(repo), headers=human.browser_headers())
    inbox = client.get("/api/blockers").json()
    assert inbox[0]["req"] == req and len(inbox[0]["blockers"]) == 2

    form = client.get(f"/api/items/{req}/spec").json()
    assert form["sections"][0]["value"] == "Upgrade FastAPI to the latest version"  # suggested from the request
    r = client.post(f"/api/items/{req}/spec", json={"values": {
        "What and why": "Upgrade FastAPI 0.110 to 0.115 for the security fix.",
        "Done when": "Existing tests pass\nuv.lock pins fastapi 0.115"}})
    assert r.status_code == 200 and r.json()["gaps"] == []
    text = (repo / "specs" / f"{req}.md").read_text()
    assert "- [ ] uv.lock pins fastapi 0.115" in text and "<!-- The technical work" in text

    # switching would carry REQ-001's files along, and they are never committed to main from its branch
    assert client.post("/api/git/switch", json={"target": "main"}).status_code == 409
    files = other["files"]
    r = client.post("/api/git/commit", json={"files": files, "message": "Project setup", "target": "main"})
    assert r.status_code == 409 and "belong to that work item" in r.json()["detail"]
    r = client.post("/api/git/commit", json={"files": files, "message": "Staging script", "target": "sdlc/REQ-001"})
    assert r.status_code == 409 and "start with REQ-001" in r.json()["detail"]
    done = client.post("/api/git/commit", json={"files": files, "message": "REQ-001: staging script",
                                               "target": "sdlc/REQ-001"}).json()
    assert not done["switched"] and done["branch"] == "sdlc/REQ-001"
    assert "scripts/staging.sh" in git(repo, "show", "--name-only", "sdlc/REQ-001")
    assert "scripts" not in git(repo, "show", "--name-only", "main")  # main is untouched
    assert client.post("/api/git/switch", json={"target": "main"}).json()["branch"] == "main"
    assert (repo / f"specs/{req}.md").exists()  # the item's own spec came along, still uncommitted
    assert blockers.find(repo, config.load(repo), req) == []
    # people only: an agent calling the API cannot commit
    assert TestClient(create_app(repo)).post("/api/git/commit", json={"files": ["x"], "message": "m",
                                                                      "target": "main"}).status_code == 403


def test_ai_suggests_the_spec_for_a_person_to_review(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = repo / "fake-claude"
    fake.write_text("#!/bin/sh\ncat <<'X'\n" + json.dumps({"type": "result", "total_cost_usd": 0.03, "result":
        'Here you go: {"What and why": "Upgrade FastAPI 0.110.0 to 0.115.6 (pyproject.toml) for the latest fixes.",'
        ' "Done when": ["Existing tests pass", "pyproject.toml and uv.lock pin fastapi 0.115.6"],'
        ' "Risk and rollback": "Risk: low. Rollback: revert the commit.", "Notes": "Assumed no API changes."}'})
        + "\nX\n")
    fake.chmod(0o755)
    monkeypatch.setenv("SDLC_CLAUDE_BIN", str(fake))
    c = config.load(repo)
    req = new_work(repo, c, "Upgrade FastAPI", "task", [], "Upgrade FastAPI to the latest version")["req"]
    client = TestClient(create_app(repo), headers=human.browser_headers())
    r = client.post(f"/api/items/{req}/spec/suggest").json()
    assert r["values"]["Done when"] == "Existing tests pass\npyproject.toml and uv.lock pin fastapi 0.115.6"
    assert "0.115.6" in r["values"]["What and why"] and r["cost_usd"] == 0.03
    assert "0.115.6" not in (repo / "specs" / f"{req}.md").read_text()  # nothing is written until a person saves


def test_stuck_worktree_agent_help_and_dependency_commands(repo: Path) -> None:
    from agentic_sdlc import events
    from agentic_sdlc.dashboard.runner import Runner

    git(repo, "checkout", "-q", "main")
    (repo / ".gitignore").write_text(".staging/\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "setup")
    c = config.load(repo)
    req = new_work(repo, c, "Upgrade FastAPI", "task", [], "x")["req"]
    blockers.write_spec(repo, state.load(repo, req), {"What and why": "Upgrade.", "Done when": "lock pins 0.115"})
    wt = repo / ".claude" / "worktrees" / "agent-1"
    git(repo, "worktree", "add", "-q", "-b", f"sdlc/{req}-T1", str(wt))
    git(repo, "worktree", "lock", str(wt))
    events.emit(repo, "run_started", req=req)
    events.emit(repo, "human_needed", req=req, detail="Bash was denied for the coder")
    found = {b["code"]: b for b in blockers.find(repo, config.load(repo), req)}
    assert set(found) == {"stuck_worktree", "agent_help"}  # the agents' working copy is not an uncommitted file
    assert found["agent_help"]["blocking"] is False and "denied" in found["agent_help"]["detail"]
    client = TestClient(create_app(repo), headers=human.browser_headers())
    assert client.post(f"/api/items/{req}/free-worktrees").json()["freed"] == [f"sdlc/{req}-T1"]
    assert not wt.exists() and git(repo, "branch", "--list", f"sdlc/{req}-T1").strip()  # the branch is kept
    assert [b["code"] for b in blockers.find(repo, config.load(repo), req)] == ["agent_help"]
    events.emit(repo, "run_started", req=req)  # a new run clears the old request
    assert blockers.find(repo, config.load(repo), req) == []

    raw = config.load(repo)
    raw["stack"]["package_manager"] = "uv"
    assert "Bash(uv lock:*)" in Runner(repo, lambda: raw).command(req)


def test_task_left_in_progress_is_reset_by_a_person(repo: Path) -> None:
    git(repo, "checkout", "-q", "main")
    (repo / ".gitignore").write_text(".staging/\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "setup")
    c = config.load(repo)
    req = new_work(repo, c, "Upgrade FastAPI", "task", [], "x")["req"]
    blockers.write_spec(repo, state.load(repo, req), {"What and why": "Upgrade.", "Done when": "lock pins 0.115"})
    git(repo, "checkout", "-q", "-B", f"sdlc/{req}")  # the item's own branch, from main
    state.start_stage(repo, req)
    state.update_task(repo, req, c, "T1", "start")
    assert [b["code"] for b in blockers.find(repo, c, req)] == ["orphan_task"]
    assert blockers.find(repo, c, req, running=True) == []  # while agents run, it is theirs
    client = TestClient(create_app(repo), headers=human.browser_headers())
    assert client.post(f"/api/items/{req}/reset-tasks").json()["reset"] == ["T1"]
    t = state.load(repo, req)["tasks"][0]
    assert t["status"] == "failed" and t["attempts"] == 1 and blockers.find(repo, c, req) == []


def test_agent_help_comes_with_next_steps(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agentic_sdlc import events

    assert blockers.help_steps("Bash access was denied for the coder")["known"]
    unknown = blockers.help_steps("The payments sandbox returned something odd")
    assert not unknown["known"] and "Explain with AI" in unknown["steps"][-1]  # always a next step

    git(repo, "checkout", "-q", "main")
    c = config.load(repo)
    req = new_work(repo, c, "Task", "task", [], "x")["req"]
    events.emit(repo, "run_started", req=req)
    events.emit(repo, "human_needed", req=req, detail="The payments sandbox returned something odd")
    fake = repo / "fake-claude"
    fake.write_text("#!/bin/sh\necho '" + json.dumps({"type": "result", "total_cost_usd": 0.004,
                    "result": '{"steps": ["Check the sandbox key in .env", "Run the agents again"]}'}) + "'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("SDLC_CLAUDE_BIN", str(fake))
    client = TestClient(create_app(repo), headers=human.browser_headers())
    r = client.post(f"/api/items/{req}/help/explain").json()
    assert r["steps"] == ["Check the sandbox key in .env", "Run the agents again"] and r["cost_usd"] == 0.004


def test_fix_commits_drops_worktree_links_and_adds_the_id(repo: Path) -> None:
    git(repo, "checkout", "-q", "main")
    c = config.load(repo)
    state.new_item(repo, c, "Earlier item")  # REQ-001 owns the fixture's sdlc/REQ-001 branch
    req = new_work(repo, c, "Task", "task", [], "x")["req"]
    git(repo, "checkout", "-q", "-b", f"sdlc/{req}")
    git(repo, "commit", "-q", "--allow-empty", "-m", f"{req}: spec")
    (repo / "notes.txt").write_text("n\n")
    git(repo, "add", "notes.txt")
    git(repo, "commit", "-q", "-m", "Project setup")  # no ID: gets one
    sub = repo / ".claude" / "worktrees" / "agent-9"
    sub.mkdir(parents=True)
    git(sub, "init", "-q")
    git(sub, "commit", "-q", "--allow-empty", "-m", "x")
    git(repo, "add", ".claude/worktrees/agent-9")
    git(repo, "commit", "-q", "-m", "Oops")  # only an agent's working copy: dropped
    git(repo, "commit", "-q", "--allow-empty", "-m", f"{req}/T1: work")
    import shutil
    shutil.rmtree(sub)  # the working copy was freed afterwards: it shows as deleted
    (repo / "notes.txt").write_text("changed, not committed\n")  # and a local change is waiting
    bad = {b["subject"]: b["fix"] for b in blockers.bad_commits(repo, req)}
    assert bad == {"Project setup": "reword", "Oops": "drop"}
    assert "bad_commits" in [b["code"] for b in blockers.find(repo, c, req)]
    client = TestClient(create_app(repo), headers=human.browser_headers())
    r = client.post(f"/api/items/{req}/fix-commits").json()
    assert "dropped" in r, r
    assert len(r["dropped"]) == 1 and len(r["reworded"]) == 1
    subjects = git(repo, "log", "--format=%s", "main..HEAD").splitlines()
    assert subjects == [f"{req}/T1: work", f"{req}: Project setup", f"{req}: spec"]
    assert blockers.bad_commits(repo, req) == []
    assert (repo / "notes.txt").read_text() == "changed, not committed\n"  # the local change is back
    assert ".claude/worktrees" not in git(repo, "ls-files")


def test_a_person_answers_the_agents_question(repo: Path) -> None:
    from agentic_sdlc import events

    git(repo, "checkout", "-q", "main")
    c = config.load(repo)
    req = new_work(repo, c, "Task", "task", [], "x")["req"]
    (repo / "docs" / "release" / req).mkdir(parents=True)
    (repo / "docs" / "release" / req / "readiness.md").write_text("# Readiness\n")
    events.emit(repo, "run_started", req=req)
    events.emit(repo, "human_needed", req=req,
                detail=f"Readiness is FAIL: decide whether to accept the gaps, then update docs/release/{req}/readiness.md")
    note = next(b for b in blockers.find(repo, c, req) if b["code"] == "agent_help")
    assert note["decision"] and note["files"][0] == f"docs/release/{req}/readiness.md"  # what it names comes first
    client = TestClient(create_app(repo), headers=human.browser_headers())
    assert client.post(f"/api/items/{req}/decision", json={"accepted": False, "note": ""}).status_code == 409
    r = client.post(f"/api/items/{req}/decision", json={"accepted": True, "note": "No performance targets for an upgrade"})
    assert r.status_code == 200
    spec = (repo / "specs" / f"{req}.md").read_text()
    assert "## Decisions" in spec and "**Accepted**: No performance targets for an upgrade" in spec
    assert "Agents asked:" in spec and not [b for b in blockers.find(repo, c, req) if b["code"] == "agent_help"]


def test_open_questions_are_answered_in_the_spec(repo: Path) -> None:
    from agentic_sdlc import questions

    git(repo, "checkout", "-q", "main")
    c = config.load(repo)
    req = new_work(repo, c, "CSV export", "feature", [], "x")["req"]
    spec = repo / "specs" / f"{req}.md"
    spec.write_text(spec.read_text() + "\n## Open questions\n<!-- Humans answer these. -->\n"
                    "- [ ] Q1: How is the user identified?\n  **Answer:**\n"
                    "- [ ] Q2 (AC-11, blocking): Pick one status (a) 413, (b) 422. Also the cap.\n  **Answer:**\n"
                    "\n## Resolved decisions\n- none\n")
    info = questions.for_item(repo, state.load(repo, req))
    assert info["open"] == 2 and info["blocking_open"] == 1
    assert [o["key"] for o in info["questions"][1]["options"]] == ["a", "b"]
    client = TestClient(create_app(repo), headers=human.browser_headers())
    r = client.post(f"/api/items/{req}/questions", json={"answers": {"Q2": "(b) 422, the cap applies after filters"}}).json()
    assert r["saved"] == ["Q2"] and r["open"] == 1 and r["blocking_open"] == 0
    text = spec.read_text()
    assert "- [x] Q2 (AC-11, blocking)" in text and "**Answer:** (b) 422, the cap applies after filters" in text
    assert "## Resolved decisions" in text and "- [ ] Q1" in text


def test_open_questions_in_bold_and_non_blocking_are_read(repo: Path) -> None:
    from agentic_sdlc import questions, trace, validate

    text = ("## Open questions\n"
            "- [ ] **Q1 (AC-32, non-blocking):** Copy as shared? (a) yes (b) per tenant\n  **Answer:**\n"
            "- [ ] **Q2 (AC-29, blocking):** Guard on zero rows?\n  **Answer:**\n"
            "- [x] **Q3 (scope, non blocking):** Sync promotions now?\n  **Answer:** no\n"
            "- [ ] Q4 (blocking): Plain form still works?\n  **Answer:**\n")
    qs = questions.parse(text)
    assert [q["id"] for q in qs] == ["Q1", "Q2", "Q3", "Q4"]
    assert [q["blocking"] for q in qs] == [False, True, False, True]
    assert [q["answered"] for q in qs] == [False, False, True, False]
    assert qs[0]["text"].startswith("Copy as shared?") and [o["key"] for o in qs[0]["options"]] == ["a", "b"]
    assert trace.answered_questions(text) == ["Q3: Sync promotions now? → no"]

    git(repo, "checkout", "-q", "main")
    c = config.load(repo)
    req = new_work(repo, c, "Bold questions", "feature", [], "x")["req"]
    spec = repo / "specs" / f"{req}.md"
    template = "".join(ln for ln in spec.read_text().splitlines(True) if "(AC-?, blocking|non-blocking)" not in ln)
    spec.write_text(template + "\n" + text)
    lint = validate.spec_lint(repo, req, "feature", config.work_type(c, "feature")["template"])
    assert "1 blocking open question(s) waiting for an answer" in lint["warnings"]
    r = questions.answer(repo, state.load(repo, req), {"Q2": "(a) refuse on zero rows"}, by="dev")
    assert r["saved"] == ["Q2"] and r["blocking_open"] == 1
    assert "- [x] **Q2 (AC-29, blocking):**" in spec.read_text()


def in_development(repo: Path) -> tuple[str, dict]:
    """REQ-001 (a task) with Development under way on its own branch sdlc/REQ-001, nothing else uncommitted."""
    (repo / "scripts" / "staging.sh").unlink()
    (repo / ".gitignore").unlink()
    c = config.load(repo)
    req = new_work(repo, c, "Upgrade FastAPI", "task", [], "x")["req"]
    assert req == "REQ-001" and git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == "sdlc/REQ-001"
    blockers.write_spec(repo, state.load(repo, req), {"What and why": "Upgrade.", "Done when": "lock pins 0.115"})
    state.start_stage(repo, req)
    return req, c


def test_files_on_the_work_item_branch_belong_to_the_item(repo: Path) -> None:
    req, c = in_development(repo)
    (repo / "tests").mkdir()
    (repo / "tests" / "test_x.py").write_text("def test_x(): assert False\n")  # the test writer at work
    assert blockers.setup_files(repo) == []
    assert "uncommitted" not in [b["code"] for b in blockers.find(repo, c, req)]
    with pytest.raises(state.StateError, match="belong to that work item"):
        blockers.commit_setup(repo, c, ["tests/test_x.py"], "Project setup", "main")
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == "sdlc/REQ-001"  # the folder stayed
    assert "tests/test_x.py" not in git(repo, "ls-tree", "-r", "--name-only", "main")


def test_setup_files_on_the_base_branch_still_block_prepare(repo: Path) -> None:
    git(repo, "checkout", "-q", "main")
    (repo / "scripts" / "x.sh").write_text("#!/bin/sh\n")
    c = config.load(repo)
    state.new_item(repo, c, "Earlier item")  # REQ-001 owns the fixture's sdlc/REQ-001 branch
    req = new_work(repo, c, "Upgrade FastAPI", "task", [], "x")["req"]
    blockers.write_spec(repo, state.load(repo, req), {"What and why": "Upgrade.", "Done when": "lock pins 0.115"})
    assert state.next_action(repo, c, req)["action"] == "run_stage"  # Development pending: `sdlc prepare` may run
    found = {b["code"]: b for b in blockers.find(repo, c, req)}
    assert set(found) == {"uncommitted"} and found["uncommitted"]["target"] == "main"
    assert "scripts/x.sh" in found["uncommitted"]["files"]
    assert blockers.find(repo, c, req, running=True) == []


def test_another_items_branch_during_development_is_the_wrong_branch(repo: Path) -> None:
    req, c = in_development(repo)
    git(repo, "checkout", "-q", "-b", "sdlc/REQ-002")
    nxt = state.next_action(repo, c, req)
    assert nxt["action"] == "human_needed" and "sdlc/REQ-002, not sdlc/REQ-001" in nxt["message"]
    found = blockers.find(repo, c, req)
    assert [b["code"] for b in found] == ["wrong_branch"] and found[0]["target"] == "sdlc/REQ-001"
    assert blockers.find(repo, c, req, running=True) == []  # never offered while agents run
    client = TestClient(create_app(repo), headers=human.browser_headers())
    assert client.post("/api/git/switch", json={"target": "sdlc/REQ-001"}).json()["branch"] == "sdlc/REQ-001"
    assert state.next_action(repo, c, req)["action"] == "run_stage"


def test_engine_stops_development_on_the_wrong_branch(repo: Path) -> None:
    req, c = in_development(repo)
    assert state.next_action(repo, c, req)["action"] == "run_stage"
    git(repo, "checkout", "-q", "-b", f"sdlc/{req}-T1")  # a coder's task branch
    assert state.next_action(repo, c, req)["action"] == "run_stage"
    git(repo, "checkout", "-q", "main")
    nxt = state.next_action(repo, c, req)
    assert nxt["action"] == "human_needed" and nxt["branch"] == "main"
    assert "This folder is on main, not sdlc/REQ-001" in nxt["message"] and f"sdlc prepare {req}" in nxt["message"]
    assert [b["code"] for b in blockers.find(repo, c, req)] == ["wrong_branch"]


def test_incident_no_commit_or_switch_while_agents_write_tests(repo: Path) -> None:
    """aide-engine REQ-001: the dashboard offered to commit the test writer's files to main mid-run."""
    from agentic_sdlc import events

    req, c = in_development(repo)
    events.emit(repo, "run_started", req=req, run="r1")
    events.emit(repo, "agent_start", req=req, agent_id="a1", agent="dev-test-writer")
    events.emit(repo, "tool_use", req=req, agent_id="a1", tool="Write", detail="tests/test_x.py")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_x.py").write_text("def test_x(): assert False\n")
    client = TestClient(create_app(repo), headers=human.browser_headers())
    item = client.get(f"/api/items/{req}").json()
    assert not [b for b in item["blockers"] if b["action"] in ("commit", "switch")]
    assert all(b["action"] not in ("commit", "switch") for i in client.get("/api/blockers").json() for b in i["blockers"])
    for url, body in (("/api/git/commit", {"files": ["tests/test_x.py"], "message": "m", "target": "main"}),
                      ("/api/git/switch", {"target": "main"})):
        r = client.post(url, json=body)
        assert r.status_code == 409 and "Agents are running on REQ-001" in r.json()["detail"]
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == "sdlc/REQ-001"
    assert state.next_action(repo, c, req)["action"] == "run_stage"
