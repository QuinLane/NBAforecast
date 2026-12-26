"""The role script only ever touches the ask login. Nothing here connects to a database."""

import runpy
from pathlib import Path

import pytest
from nbaforecast.config.settings import get_settings

SCRIPT = Path(__file__).parents[3] / "scripts" / "create_ask_role.py"


@pytest.mark.parametrize("username", ["postgres", "someone_else"])
def test_refuses_any_other_login(monkeypatch: pytest.MonkeyPatch, username: str) -> None:
    # Port 1 is never a Postgres server, so a missing check fails here instead of changing a login.
    monkeypatch.setattr(
        get_settings(), "postgres_url", "postgresql://admin:x@127.0.0.1:1/none?connect_timeout=2"
    )
    monkeypatch.setattr(
        get_settings(), "ask_postgres_url", f"postgresql://{username}:x@127.0.0.1:1/none"
    )
    with pytest.raises(SystemExit, match="nbaforecast_ask"):
        runpy.run_path(str(SCRIPT), run_name="__main__")
