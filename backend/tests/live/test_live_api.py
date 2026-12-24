"""The live endpoints over a fake Redis."""

from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest_asyncio
from nbaforecast.api.deps import get_live_store
from nbaforecast.api.main import app
from nbaforecast.live.schemas import LiveWinProb
from nbaforecast.live.store import LiveStore
from redis.exceptions import ConnectionError as RedisConnectionError

MakeUpdate = Callable[..., LiveWinProb]


class BrokenStore:
    """Every read fails the way redis-py fails when the server is down."""

    async def list_games(self) -> Any:
        raise RedisConnectionError("refused")

    async def get(self, game_id: str) -> Any:
        raise RedisConnectionError("refused")


@pytest_asyncio.fixture
async def api(store: LiveStore) -> AsyncIterator[httpx.AsyncClient]:
    """The app without its lifespan, so no MLflow is needed."""
    app.dependency_overrides[get_live_store] = lambda: store
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as client:
        yield client
    app.dependency_overrides.clear()


async def test_no_games_is_an_empty_list(api: httpx.AsyncClient) -> None:
    response = await api.get("/live/games")
    assert response.status_code == 200
    assert response.json() == {"games": []}


async def test_list_shows_the_published_state(
    api: httpx.AsyncClient, store: LiveStore, make_update: MakeUpdate
) -> None:
    await store.publish(make_update(10))
    [game] = (await api.get("/live/games")).json()["games"]
    assert game["home_team"]["abbreviation"] == "HOM"
    assert game["point"]["home_win_prob"] == 0.6
    assert game["stale"] is False


async def test_redis_down_is_a_503(api: httpx.AsyncClient) -> None:
    app.dependency_overrides[get_live_store] = BrokenStore
    response = await api.get("/live/games")
    assert response.status_code == 503
    assert response.json()["detail"] == "live updates are unavailable"
