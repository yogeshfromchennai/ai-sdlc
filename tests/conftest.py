import pytest

from agentic_sdlc import human


@pytest.fixture(autouse=True)
def person_at_terminal(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Tests drive the CLI as a person in a terminal who confirms. Tests of the agent path undo this."""
    # never the real connectors of whoever runs the tests
    monkeypatch.setenv("SDLC_CONNECTORS_FILE", str(tmp_path_factory.mktemp("connectors") / "connectors.json"))
    monkeypatch.setattr(human, "interactive", lambda: True)
    monkeypatch.setattr(human, "confirm_in_terminal", lambda summary, req, assume_yes=False: True)
