"""Smoke test: the Prefect flows and deployment import and are wired correctly."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from nbaforecast.ingestion.assists import AssistResult
from nbaforecast.ingestion.flows import ingest
from nbaforecast.ingestion.flows.ingest import backfill_era, backfill_season, ingest_daily


def test_flows_are_named() -> None:
    assert backfill_season.name == "backfill-season"
    assert ingest_daily.name == "ingest-daily"
    assert backfill_era.name == "backfill-era"


@pytest.mark.parametrize(
    ("flow", "argument"), [(ingest_daily, "2026-01-10"), (backfill_season, "2025-26")]
)
async def test_assists_are_refilled_after_the_games_load(
    monkeypatch: pytest.MonkeyPatch, flow: Any, argument: str
) -> None:
    steps = MagicMock()
    steps.fill_assists = AsyncMock(return_value=AssistResult([], [], []))
    steps.run_games = AsyncMock(return_value=[])
    monkeypatch.setattr(ingest, "fill_assists", steps.fill_assists)
    monkeypatch.setattr(ingest, "_run_games", steps.run_games)
    monkeypatch.setattr(ingest, "ObjectStore", MagicMock())
    monkeypatch.setattr(ingest, "get_sessionmaker", lambda: MagicMock(return_value=AsyncMock()))
    for step in ("seed_reference_tables", "ingest_schedule", "refresh_team_game_features"):
        monkeypatch.setattr(ingest, step, AsyncMock(return_value=[]))

    await flow.fn(argument)

    assert [call[0] for call in steps.mock_calls] == ["run_games", "fill_assists"]


def test_backfill_entrypoint_imports() -> None:
    from nbaforecast.entrypoints.backfill import main

    assert callable(main)


def test_deployment_builder_imports() -> None:
    from nbaforecast.ingestion.flows.deployment import build_daily_deployment, serve_ingestion

    assert callable(build_daily_deployment)
    assert callable(serve_ingestion)
