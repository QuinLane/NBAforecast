"""Fixtures for the live tests: a fake Redis and sample updates."""

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

import fakeredis
import pytest
import pytest_asyncio
from nbaforecast.live.schemas import LiveTeam, LiveWinProb
from nbaforecast.live.store import LiveStore
from nbaforecast.models.win_probability.timeline import WinProbabilityPoint

HOME = LiveTeam(team_id=1, abbreviation="HOM", full_name="Home Team")
AWAY = LiveTeam(team_id=2, abbreviation="AWY", full_name="Away Team")


@pytest_asyncio.fixture
async def redis_client() -> AsyncIterator[Any]:
    client = fakeredis.FakeAsyncRedis(decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def store(redis_client: Any) -> LiveStore:
    return LiveStore(redis_client, stale_after_seconds=45)


@pytest.fixture
def make_update() -> Callable[..., LiveWinProb]:
    def make(home_score: int = 10, **changes: Any) -> LiveWinProb:
        point = WinProbabilityPoint(
            event_num=home_score,
            period=1,
            clock="5:00",
            seconds_remaining=2460,
            home_score=home_score,
            away_score=8,
            home_win_prob=0.6,
            description="Made shot",
            drivers=[],
        )
        fields: dict[str, Any] = {
            "game_id": "g1",
            "mode": "live",
            "status": "live",
            "status_text": "Q1 5:00",
            "start_time": None,
            "home_team": HOME,
            "away_team": AWAY,
            "point": point,
            "seen_at": datetime(2025, 10, 21, tzinfo=UTC),
            **changes,
        }
        return LiveWinProb(**fields)

    return make
