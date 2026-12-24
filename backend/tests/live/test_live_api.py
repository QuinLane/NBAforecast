"""The live endpoints over a fake Redis."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import fakeredis
import httpx
import pytest
import pytest_asyncio
import uvicorn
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
    assert (await api.get("/live/games/g1/stream")).status_code == 503


async def test_stream_of_an_unknown_game_is_a_404(api: httpx.AsyncClient) -> None:
    assert (await api.get("/live/games/nope/stream")).status_code == 404


async def test_stream_of_a_finished_game_sends_the_result_and_ends(
    api: httpx.AsyncClient, store: LiveStore, make_update: MakeUpdate
) -> None:
    await store.publish(make_update(status="final"))
    response = await api.get("/live/games/g1/stream")
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "no-transform" in response.headers["cache-control"]
    event_id, data = response.text.strip().split("\n")
    state = json.loads(data.removeprefix("data: "))
    assert state["status"] == "final"
    assert event_id == f"id: {state['version']}"


@pytest.fixture
async def server_url(store: LiveStore) -> AsyncIterator[str]:
    """The app on a real local port: an in-process transport cannot stream or disconnect."""
    app.dependency_overrides[get_live_store] = lambda: store
    config = uvicorn.Config(app, port=0, lifespan="off", log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    async with asyncio.timeout(10):
        while not server.started:
            await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/api/v1"
    server.should_exit = True
    await task
    app.dependency_overrides.clear()


async def _states(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    async for line in response.aiter_lines():
        if line.startswith("data: "):
            yield json.loads(line.removeprefix("data: "))


async def test_updates_reach_every_connected_viewer_as_they_happen(
    server_url: str, store: LiveStore, make_update: MakeUpdate
) -> None:
    await store.publish(make_update(10))
    url = f"{server_url}/live/games/g1/stream"
    async with (
        asyncio.timeout(10),
        httpx.AsyncClient() as client,
        client.stream("GET", url) as one,
        client.stream("GET", url) as two,
    ):
        viewers = [_states(one), _states(two)]
        for viewer in viewers:
            assert (await anext(viewer))["point"]["home_score"] == 10
        await store.publish(make_update(12))
        for viewer in viewers:
            assert (await anext(viewer))["point"]["home_score"] == 12


async def test_viewers_hold_one_connection_each_and_give_it_back(
    server_url: str, make_update: MakeUpdate
) -> None:
    """Two connections: one viewer's subscription, and one for ordinary reads."""
    small_pool = fakeredis.FakeAsyncRedis(decode_responses=True, max_connections=2)
    store = LiveStore(small_pool)
    app.dependency_overrides[get_live_store] = lambda: store
    await store.publish(make_update())
    url = f"{server_url}/live/games/g1/stream"
    async with asyncio.timeout(10), httpx.AsyncClient() as client:
        async with client.stream("GET", url) as response:
            await anext(_states(response))
            # A second subscription leaves no connection for its first read.
            assert await _status(client, url) == 503
        while (await _status(client, url)) != 200:  # the first viewer has left
            await asyncio.sleep(0.02)
    await small_pool.aclose()


async def _status(client: httpx.AsyncClient, url: str) -> int:
    async with client.stream("GET", url) as response:
        return response.status_code
