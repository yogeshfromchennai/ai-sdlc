"""Settings > Connectors (secrets never in a file or a response) and the AI usage / human effort columns."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentic_sdlc import config, connectors, effort, events, human, state
from agentic_sdlc.cli import main
from agentic_sdlc.dashboard.server import create_app

ENV = list(connectors.FIELDS)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """An in-memory credential store, and an environment without any connector values."""
    kept: dict[str, str] = {}

    def secret(action: str, key: str, value: str = "") -> str | None:
        if action == "set":
            kept[key] = value
        elif action == "delete":
            kept.pop(key, None)
        return kept.get(key) if action == "get" else None

    monkeypatch.setattr(connectors, "_secret", secret)
    monkeypatch.setattr(connectors, "_base", {})
    for k in ENV:
        monkeypatch.setenv(k, "")  # registers the original value, so it is restored after the test
        monkeypatch.delenv(k)
    return kept


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "answers.json").write_text(json.dumps({"project": {"name": "demo", "type": "new"}}))
    assert main(["init", "--answers", "answers.json"]) == 0
    return tmp_path


@pytest.fixture
def client(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("SDLC_DASHBOARD_USERS", str(tmp_path / "users.json"))
    c = TestClient(create_app(repo), headers=human.browser_headers())
    r = c.post("/api/auth/setup", json={"username": "tester", "password": "only-for-this-test-1"})
    assert r.status_code == 200, r.text
    return c


JIRA = {"JIRA_BASE_URL": "https://shop.atlassian.net/", "JIRA_EMAIL": "a@example.com", "JIRA_API_TOKEN": "fake-token"}


def test_secret_goes_to_the_credential_store_only(store, client, repo) -> None:
    r = client.put("/api/connectors/jira", json={"values": JIRA})
    assert r.status_code == 200, r.text
    assert store == {"JIRA_API_TOKEN": "fake-token"}
    assert connectors.os.environ["JIRA_API_TOKEN"] == "fake-token"
    assert connectors.os.environ["JIRA_BASE_URL"] == "https://shop.atlassian.net"
    assert "fake-token" not in connectors.path().read_text()
    assert "fake-token" not in r.text + client.get("/api/connectors").text
    assert "fake-token" not in (repo / events.EVENTS_FILE).read_text()
    token = next(f for f in r.json()[0]["fields"] if f["key"] == "JIRA_API_TOKEN")
    assert token["set"] and token["source"] == "settings" and token["value"] == ""


def test_saving_needs_a_signed_in_person(store, client, repo) -> None:
    client.headers.pop("X-SDLC-Human")
    assert client.put("/api/connectors/jira", json={"values": JIRA}).status_code == 403
    assert TestClient(create_app(repo)).get("/api/connectors").status_code == 401
    assert store == {}


def test_saved_wins_over_env_and_removing_goes_back(store, monkeypatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "from-env")
    connectors.save("github", {"GH_TOKEN": "saved"})
    assert connectors.os.environ["GH_TOKEN"] == "saved"
    connectors.save("github", {}, ["GH_TOKEN"])
    assert connectors.os.environ["GH_TOKEN"] == "from-env" and store == {}


def test_apply_after_a_restart(store, monkeypatch) -> None:
    connectors.save("jira", JIRA)
    for k in JIRA:
        monkeypatch.delenv(k)
    assert connectors.apply() == sorted(JIRA)
    assert connectors.os.environ["JIRA_API_TOKEN"] == "fake-token"


def test_secret_is_not_sent_to_a_new_address(store) -> None:
    connectors.save("jira", JIRA)
    with pytest.raises(connectors.ConnectorError, match="address changed"):
        connectors.save("jira", {"JIRA_BASE_URL": "https://other.example"})
    assert connectors.os.environ["JIRA_BASE_URL"] == "https://shop.atlassian.net"
    connectors.save("jira", {"JIRA_BASE_URL": "https://other.example", "JIRA_API_TOKEN": "fake-2"})


@pytest.mark.parametrize("name,values", [
    ("jira", {"JIRA_BASE_URL": "http://shop.atlassian.net"}),
    ("jira", {"JIRA_EMAIL": "a@b.c\nX: y"}),
    ("jira", {"GH_TOKEN": "x"}),
    ("claude", {"SDLC_CLAUDE_BIN": "claude"}),
    ("potpie", {"CONTEXT_ENGINE_NEO4J_URI": "https://db"}),
    ("nope", {}),
])
def test_bad_values_are_refused(store, name, values) -> None:
    with pytest.raises(connectors.ConnectorError):
        connectors.save(name, values)
    assert not connectors.path().exists()


def test_import_from_env(store, monkeypatch) -> None:
    for k, v in JIRA.items():
        monkeypatch.setenv(k, v)
    assert sorted(connectors.import_env()) == sorted(JIRA)
    assert connectors.import_env() == []
    assert store == {"JIRA_API_TOKEN": "fake-token"}


# ---- effort ----

def ev(ts: str, event: str, **kw) -> dict:
    return {"ts": f"2026-12-01T{ts}:00+00:00", "event": event, "req": "REQ-001", **kw}


TOKENS = {"model": "claude-opus-5-5", "input_tokens": 1_000_000}  # $4.00


def test_ai_cost_is_not_counted_twice() -> None:
    evs = [ev("10:00", "run_started", run="a"), ev("10:10", "usage", **TOKENS),
           ev("10:30", "run_finished", run="a", cost_usd=3.0),  # reported: used instead of the tokens
           ev("11:00", "run_started", run="b"), ev("11:15", "usage", **TOKENS), ev("11:30", "run_finished", run="b"),
           ev("12:00", "codegraph_updated", cost_usd=0.5)]
    assert effort.ai(evs, {}, set(), "")["REQ-001"] == {"cost_usd": 7.5, "hours": 1.0, "runs": 2, "estimated": True}


def test_ai_run_without_an_end() -> None:
    evs = [ev("10:00", "run_started", run="a"), ev("10:30", "tool_use")]
    now = "2026-12-01T12:00:00+00:00"
    assert effort.ai(evs, {}, set(), now)["REQ-001"]["hours"] == 0.5  # crashed: until its last sign of life
    assert effort.ai(evs, {}, {"REQ-001"}, now)["REQ-001"]["hours"] == 2.0  # still working


def test_human_estimate(repo: Path) -> None:
    c = config.load(repo)
    state.new_item(repo, c, "Refunds")
    item = state.load(repo, "REQ-001")
    assert effort.human(repo, item, c) is None  # nothing written yet: no made-up number
    item["tasks"] = [{"size": "S", "status": "done"}, {"size": "L", "status": "pending"}]
    for s in item["stages"].values():
        s["status"] = "skipped"
    item["stages"]["qa"]["status"] = "pending"
    h = effort.human(repo, item, {})
    assert (h["hours"], h["done_hours"], h["rough"]) == (14.4, 2.0, False)  # (2 + 10) + 20% for QA
    assert effort.human(repo, item, {"human_effort": {"hours": {"L": 20}}})["hours"] == 26.4


def test_effort_endpoint(store, client, repo) -> None:
    state.new_item(repo, config.load(repo), "Refunds")
    assert client.get("/api/effort").json() == {"REQ-001": {"ai": None, "human": None}}
