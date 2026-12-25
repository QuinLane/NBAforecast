"""The store against a real Redis: the parts a fake could get wrong.

Skipped when no server answers, except in CI, which provides one: there a skip would hide a
broken setup, so it fails instead.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Callable
from uuid import uuid4

import pytest
import pytest_asyncio
import redis.asyncio as redis
from nbaforecast.live.schemas import LiveWinProb
from nbaforecast.live.store import LiveStore
from redis.exceptions import RedisError

pytestmark = pytest.mark.real_redis


@pytest_asyncio.fixture
async def real_store() -> AsyncIterator[LiveStore]:
    url = os.environ.get("NBAF_REDIS_URL", "redis://localhost:6379/0")
    client = redis.from_url(url, decode_responses=True, socket_connect_timeout=2)
    try:
        await client.ping()
    except RedisError as exc:
        await client.aclose()
        if os.environ.get("CI"):
            pytest.fail(f"CI must provide Redis: {exc}")
        pytest.skip("no Redis server")
    yield LiveStore(client, stale_after_seconds=1)
    await client.aclose()


async def test_follow_streams_goes_stale_and_ends(
    real_store: LiveStore, make_update: Callable[..., LiveWinProb]
) -> None:
    game_id = f"test-{uuid4()}"  # never touches a real game's keys
    try:
        await real_store.publish(make_update(10, game_id=game_id))
        seen: list[tuple[int, str, bool]] = []
        async with asyncio.timeout(15):
            async for state in real_store.follow(game_id, check_seconds=0.2):
                if state is None:
                    continue
                assert state.point is not None
                seen.append((state.point.home_score, state.status, state.stale))
                if len(seen) == 1:
                    await real_store.publish(make_update(12, game_id=game_id))
                elif state.stale:  # the heartbeat really expired
                    await real_store.publish(make_update(14, game_id=game_id, status="final"))
        assert seen == [
            (10, "live", False),
            (12, "live", False),
            (12, "live", True),
            (14, "final", False),
        ]
    finally:
        await real_store.clear(game_id)
