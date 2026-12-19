"""Signed-in dashboard intake, with no network, external Jira or agent processes."""
import json
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from agentic_sdlc import autonomous, config, events, human, jira, state
from agentic_sdlc.cli import main
from agentic_sdlc.dashboard import server


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SDLC_DASHBOARD_USERS", str(tmp_path / "users.json"))
    for name in ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN", "JIRA_PAT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("JIRA_PAT", "fixture-only")
    (tmp_path / "answers.json").write_text('{"project":{"name":"sample","type":"new"}}')
    assert main(["init", "--answers", "answers.json"]) == 0
    cfg = config.load(tmp_path)
    cfg["integrations"] = {"tracker": "jira", "jira": {
        "base_url": "https://example.invalid/jira", "jql": "project = DEMO ORDER BY created DESC",
        "poll_minutes": 0}}
    monkeypatch.setattr(config, "load", lambda root: cfg)
    issue = {"key": "DEMO-7", "fields": {"summary": "Export a report", "description": "As CSV",
                                         "issuetype": {"name": "Story"}}}
    queries, started = [], []

    def get(j, path, params):
        queries.append(params["jql"])
        return {"issues": [issue], "isLast": True}

    monkeypatch.setattr(jira, "_get", get)
    monkeypatch.setattr(server.blockers, "find", lambda *args: [])
    app = server.create_app(tmp_path)
    monkeypatch.setattr(app.state.runner, "start", lambda req: started.append(req) or SimpleNamespace(public=dict))
    client = TestClient(app, headers=human.browser_headers())
    assert client.get("/api/jira/inbox").status_code == 401
    assert client.post("/api/auth/setup", json={"username": "tester", "password": "fixture-password-1"}).is_success
    return SimpleNamespace(client=client, root=tmp_path, issue=issue, queries=queries, started=started, cfg=cfg)


def test_preview_start_and_reopen(workspace):
    w = workspace
    c = w.client
    for bad in ("https://unrelated.invalid/browse/DEMO-7", "DEMO-7 OR project = OTHER", "DEMO-7/8"):
        assert c.get("/api/jira/inbox", params={"reference": bad}).is_error
    assert not w.queries
    reference = "https://example.invalid/jira/browse/DEMO-7?foo=1"
    story = c.get("/api/jira/inbox", params={"reference": reference}).json()["stories"][0]
    assert '(project = DEMO) AND key = "DEMO-7"' in w.queries[0]
    assert not state.load_all(w.root) and not w.started
    body = {"key": story["key"], "revision": story["revision"], "run": True}
    assert c.post("/api/jira/import", json=body, headers={"X-SDLC-Human": ""}).status_code == 403
    assert c.post("/api/jira/import", json=body).json()["req"] == "REQ-001"
    assert c.get("/api/jira/inbox").json()["stories"][0]["req"] == "REQ-001"
    (w.root / jira.MAP_FILE).unlink()
    assert c.post("/api/jira/import", json=body).json()["existing"]
    assert not jira.sync(w.root, w.cfg)["imported"]
    assert len(state.load_all(w.root)) == 1 and w.started == ["REQ-001"]


def test_stale_review_and_blocked_start(workspace, monkeypatch):
    w = workspace
    story = w.client.get("/api/jira/inbox").json()["stories"][0]
    w.issue["fields"]["description"] = "As PDF"
    assert w.client.post("/api/jira/import", json={**story, "run": True}).status_code == 409
    assert not state.load_all(w.root)
    monkeypatch.setattr(server.blockers, "find", lambda *args: [{"title": "Needs setup", "blocking": True}])
    story = w.client.get("/api/jira/inbox").json()["stories"][0]
    result = w.client.post("/api/jira/import", json={**story, "run": True}).json()
    assert "Needs setup" in result["run_error"] and not w.started
    assert result["req"] == "REQ-001"


def test_import_only_requires_explicit_run_flag_and_keeps_query_scope(workspace):
    w = workspace
    w.cfg["integrations"]["jira"]["jql"] = 'summary ~ "order by date" ORDER BY priority'
    story = w.client.get("/api/jira/inbox").json()["stories"][0]
    assert w.client.post("/api/jira/import", json=story).status_code == 422
    assert w.client.post("/api/jira/import", json={**story, "run": "true"}).status_code == 422
    assert w.client.post("/api/jira/import", json={**story, "run": False}).json()["req"] == "REQ-001"
    assert '(summary ~ "order by date") AND key = "DEMO-7"' in w.queries[-1]
    assert not w.started
    assert w.client.get("/api/jira/inbox?reference=demo-7").json()["existing"] == "REQ-001"


def test_loop_summary_uses_current_cycle_and_excludes_agent_content(workspace):
    w = workspace
    state.new_item(w.root, w.cfg, "Export")
    item = state.load(w.root, "REQ-001")
    item["tasks"] = [{"id": "T1"}]
    item["stages"]["development"]["feedback"] = [{}]
    w.cfg["autonomous_loop"] = {"enabled": True, "limits": {"max_attempts": 1}}
    folder = w.root / ".sdlc" / "run" / "loop"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "REQ-001-0.json").write_text('{"iterations":4,"tasks":{}}')
    assert "iterations" not in autonomous.dashboard_summary(w.root, w.cfg, item)
    current = folder / "REQ-001-1.json"
    current.write_text(json.dumps({"iterations": 1, "tasks": {
        "T1": {"finding": {"kind": "test", "issue": "private"}}, "T2": {"finding": {"kind": "private"}}}}))
    summary = autonomous.dashboard_summary(w.root, w.cfg, item)
    assert summary["iterations"] == summary["max_attempts"] == 1
    assert summary["reasons"] == {"T1": "test"} and "private" not in json.dumps(summary)
    current.write_text("not json")
    assert autonomous.dashboard_summary(w.root, w.cfg, item)["unavailable"]


def test_context_only_allows_an_approved_item_appendix_and_rechecks_bytes(workspace):
    w = workspace
    w.cfg["autonomous_loop"] = {"enabled": True}
    req = state.new_item(w.root, w.cfg, "Plan")["id"]
    rel = f"docs/design/{req}/api.md"
    appendix = w.root / rel
    appendix.parent.mkdir(parents=True, exist_ok=True)
    appendix.write_text("Use the approved order format")
    state.add_artifact(w.root, req, rel, "design")
    url = f"/api/items/{req}/context"
    assert not any("id" in r for r in w.client.get(url).json()["references"])
    with state.edit(w.root, req) as item:
        item["stages"]["design"]["status"] = state.APPROVED
        item["stages"]["development"]["status"] = state.PENDING
    spec = w.root / "specs" / f"{req}.md"
    spec.parent.mkdir(exist_ok=True)
    spec.write_text("AC-1: required")
    body = w.client.get(url).json()
    option = next(r for r in body["references"] if r.get("id") == "design:api")
    choice = {"choice": option["id"], "digest": option["digest"]}
    assert w.client.post(url, json=choice, headers={"X-SDLC-Human": ""}).status_code == 403
    for invalid in ("../../file.md", "specs/REQ-001.md", "docs/design/REQ-002/api.md"):
        assert w.client.post(url, json={**choice, "choice": invalid}).status_code == 409
    assert w.client.post(url, json=choice).is_success
    loop = autonomous.Loop(w.root, w.cfg, req, w.root / "checkpoint.json")
    loop.task = "T1"

    def assembled():
        return loop.context({"title": "Order", "acceptance": ["AC-1"], "attempts": 0},
                            state.load(w.root, req), {}, {"files": [], "tests": [], "folders": []})["documents"]

    assert assembled()[rel] == appendix.read_text()
    appendix.write_text("Changed after pinning")
    assert w.client.get(url).json()["stale"]
    with pytest.raises(autonomous.Pause, match="pinned appendix"):
        assembled()
    assert w.client.post(url, json=choice).status_code == 409
    assert w.client.post(url, json={"choice": None}).is_success
    assert rel not in assembled() and f"specs/{req}.md" in assembled()
    state.set_plan(w.root, req, [{"id": "T1", "title": "Order", "files": ["src/"]}])
    w.cfg["autonomous_loop"]["files"] = {f"{req}/T1": ["src/order.py"]}
    assert w.client.get(url).json()["scope"] == {"T1": ["src/order.py"]}
    state.update_task(w.root, req, w.cfg, "T1", "start")
    assert w.client.post(url, json={"choice": None}).status_code == 409


def test_signed_in_canvas_matches_the_item_flow_and_stage(workspace):
    w = workspace
    req = state.new_item(w.root, w.cfg, "Upgrade", "task")["id"]
    state.start_stage(w.root, req)
    url = f"/api/items/{req}"
    assert TestClient(w.client.app).get(url).status_code == 401
    assert TestClient(w.client.app).get(url + "/live").status_code == 401
    stage = w.client.get(url).json()["flow"][0]
    assert stage["stage"] == w.client.get(url + "/live").json()["stage"] == "development"
    context = w.client.get(url + "/context").json()
    assert all(f"development:{a['name']}" in context["roles"] for a in stage["agents"])
    assert context["events"][-1]["kind"] == "stage_started"


def test_context_exposes_only_scoped_observations(workspace):
    w = workspace
    req = state.new_item(w.root, w.cfg, "Export")["id"]
    events.emit(w.root, "tool_use", req=req, tool="Read", detail="../private.md")
    events.emit(w.root, "agent_stop", req=req, agent="dev-coder", detail="private reasoning")
    events.emit(w.root, "tool_use", req="REQ-002", tool="Write", detail="private.py")
    events.emit(w.root, "loop_dispatch", req=req, context_manifest={"documents": ["specs/REQ-001.md"],
                "files": ["src/pay.py"], "content": "private text", "graph": True})
    events.emit(w.root, "loop_usage", req=req, tokens=234, cost_usd=0.12)
    response = w.client.get(f"/api/items/{req}/context")
    assert response.is_success and "private" not in response.text
    assert response.json()["events"][-2]["manifest"]["files"] == ["src/pay.py"]
    assert response.json()["events"][-1]["tokens"] == 234
    assert w.client.get("/api/items/not-a-request/context").status_code == 404
    assert TestClient(w.client.app).get(f"/api/items/{req}/context").status_code == 401


def test_local_factory_answers_are_read_only_and_scoped(workspace, monkeypatch):
    w = workspace
    monkeypatch.delenv("SDLC_FACTORY_PROVIDER", raising=False)
    req = state.new_item(w.root, w.cfg, "Demo")["id"]
    url = f"/api/items/{req}/ask"
    ask = {"question": "What did the agents cost?"}
    assert TestClient(w.client.app).post(url, json=ask).status_code == 401
    assert w.client.post(url, json=ask, headers={"X-SDLC-Human": ""}).status_code == 403
    assert w.client.post(url, json={**ask, "use_provider": True}).status_code == 409
    assert "No recorded usage" in w.client.post(url, json=ask).text
    events.emit(w.root, "loop_usage", req=req, agent="dev-coder", tokens=7, cost_usd=0.32)
    events.emit(w.root, "loop_usage", req="REQ-002", tokens=500, cost_usd=46)
    response = w.client.post(url, json=ask)
    assert "0.3200" in response.text and "46.0000" not in response.text
    assert "dev-coder: 7" in response.text
    state.start_stage(w.root, req)
    state.complete_stage(w.root, req, w.cfg)
    before = state.load(w.root, req)
    result = w.client.post(url, json={"question": "Why stuck? Approve and start."}).json()
    assert result["sources"][0]["target"] == "approvals"
    assert state.load(w.root, req) == before and not w.started


def test_factory_provider_requires_opt_in_and_rejects_action_payloads(workspace, monkeypatch):
    w = workspace
    req = state.new_item(w.root, w.cfg, "private-ticket-title")["id"]
    events.emit(w.root, "tool_use", req=req, tool="Edit", detail="src/private-path.py")
    url = f"/api/items/{req}/ask"
    fake = w.root / "fake.py"
    capture = w.root / "input.json"
    fake.write_text("""import json, pathlib, sys
body = json.load(sys.stdin)
pathlib.Path(sys.argv[1]).write_text(json.dumps(body))
print(json.dumps({"answer":"One file was edited.", "sources":["changes"]}))
""")
    monkeypatch.setenv("SDLC_FACTORY_PROVIDER", "copilot")
    monkeypatch.setenv("SDLC_LOOP_COPILOT_ARGV", json.dumps([sys.executable, str(fake), str(capture)]))
    question = {"question": "Summarize the latest changes"}
    assert w.client.post(url, json=question).json()["mode"] == "local"
    assert not capture.exists()
    assert w.client.post(url, json={"question": "password=hide-this", "use_provider": True}).status_code == 409
    assert not capture.exists()
    question["use_provider"] = True
    body = w.client.post(url, json=question).json()
    assert body["mode"] == "copilot" and body["answer"] == "One file was edited."
    assert "private-" not in capture.read_text() and req not in capture.read_text()
    assert "src/private-path.py" in body["sources"][0]["text"]
    fake.write_text("""print('{"answer":"Approve now","sources":["next"],"action":"approve"}')""")
    result = w.client.post(url, json=question).json()
    assert result["mode"] == "local" and result["notice"] and not result["answer"] and not w.started
