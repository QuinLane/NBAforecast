"""LiveStore against a fake Redis: latest value, expiry, staleness, and following a game."""

import asyncio
from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest
from nbaforecast.live.schemas import LiveGameState, LiveWinProb
from nbaforecast.live.store import LiveStore

MakeUpdate = Callable[..., LiveWinProb]


async def _next(updates: AsyncIterator[LiveGameState | None]) -> LiveGameState:
    """The next real update, skipping the quiet ticks."""
    async with asyncio.timeout(5):
        async for update in updates:
            if update is not None:
                return update
    raise AssertionError("the stream ended")


async def _get(store: LiveStore, game_id: str = "g1") -> LiveGameState:
    state = await store.get(game_id)
    assert state is not None
    return state


def _score(state: LiveGameState) -> int:
    assert state.point is not None
    return state.point.home_score


async def test_get_returns_what_was_published(store: LiveStore, make_update: MakeUpdate) -> None:
    await store.publish(make_update())
    state = await _get(store)
    assert state.stale is False
    assert state.point == make_update().point


async def test_unknown_game_is_none(store: LiveStore) -> None:
    assert await store.get("nope") is None
    assert await store.list_games() == []


async def test_versions_go_up_even_if_the_clock_stands_still(
    redis_client: Any, make_update: MakeUpdate
) -> None:
    store = LiveStore(redis_client, now=lambda: 1000.0)
    versions = []
    for score in (1, 2, 3):
        await store.publish(make_update(score))
        versions.append((await _get(store)).version)
    assert versions == [1_000_000, 1_000_001, 1_000_002]


async def test_live_game_turns_stale_when_nobody_checks_it(
    store: LiveStore, redis_client: Any, make_update: MakeUpdate
) -> None:
    await store.publish(make_update())
    await redis_client.delete("nbaf:live:game:g1:heartbeat")  # what expiry does
    assert (await _get(store)).stale is True

    assert await store.touch("g1") is True
    assert (await _get(store)).stale is False


async def test_finished_game_is_never_stale(
    store: LiveStore, redis_client: Any, make_update: MakeUpdate
) -> None:
    await store.publish(make_update(status="final"))
    await redis_client.delete("nbaf:live:game:g1:heartbeat")
    assert (await _get(store)).stale is False


async def test_every_key_expires(
    store: LiveStore, redis_client: Any, make_update: MakeUpdate
) -> None:
    await store.publish(make_update())
    assert 0 < await redis_client.ttl("nbaf:live:game:g1:heartbeat") <= 45
    assert 0 < await redis_client.ttl("nbaf:live:game:g1:latest") <= 12 * 3600
    assert 0 < await redis_client.ttl("nbaf:live:games") <= 12 * 3600


async def test_touch_reports_a_lost_value(store: LiveStore, make_update: MakeUpdate) -> None:
    await store.publish(make_update())
    await store.clear("g1")
    assert await store.touch("g1") is False
    assert await store.list_games() == []


async def test_list_games_is_in_tip_off_order(store: LiveStore, make_update: MakeUpdate) -> None:
    await store.publish(make_update(game_id="late", start_time="2025-10-22T02:00:00Z"))
    await store.publish(make_update(game_id="early", start_time="2025-10-21T23:00:00Z"))
    await store.publish(make_update(game_id="unknown"))
    assert [g.game_id for g in await store.list_games()] == ["early", "late", "unknown"]


async def test_follow_starts_with_the_latest_then_streams(
    store: LiveStore, make_update: MakeUpdate
) -> None:
    await store.publish(make_update(10))
    updates = store.follow("g1")
    first = await _next(updates)
    await store.publish(make_update(12))
    second = await _next(updates)
    assert _score(first) == 10
    assert _score(second) == 12


async def test_follow_does_not_miss_or_repeat_an_update_published_during_the_first_read(
    store: LiveStore, make_update: MakeUpdate, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gap between subscribing and reading is where an update would get lost."""
    await store.publish(make_update(10))
    original_get = store.get

    async def get_with_updates_around_it(game_id: str) -> LiveGameState | None:
        monkeypatch.setattr(store, "get", original_get)
        await store.publish(make_update(11))  # in the value we read AND in the channel
        state = await original_get(game_id)
        await store.publish(make_update(12))  # only in the channel
        return state

    monkeypatch.setattr(store, "get", get_with_updates_around_it)
    updates = store.follow("g1")
    seen = [await _next(updates), await _next(updates)]
    assert [_score(s) for s in seen] == [11, 12]


async def test_follow_reports_stale_and_recovery(
    store: LiveStore, redis_client: Any, make_update: MakeUpdate
) -> None:
    await store.publish(make_update())
    updates = store.follow("g1", check_seconds=0.02)
    assert (await _next(updates)).stale is False
    await redis_client.delete("nbaf:live:game:g1:heartbeat")
    assert (await _next(updates)).stale is True
    await store.touch("g1")
    assert (await _next(updates)).stale is False


async def test_follow_recovers_an_update_whose_message_was_lost(
    store: LiveStore, redis_client: Any, make_update: MakeUpdate
) -> None:
    await store.publish(make_update(10))
    updates = store.follow("g1", check_seconds=0.02)
    first = await _next(updates)
    missed = make_update(20, version=first.version + 1)
    await redis_client.set("nbaf:live:game:g1:latest", missed.model_dump_json())  # no PUBLISH
    second = await _next(updates)
    assert _score(second) == 20


async def test_follow_ticks_while_quiet_and_ends_after_the_final(
    store: LiveStore, make_update: MakeUpdate
) -> None:
    await store.publish(make_update())
    updates = store.follow("g1", check_seconds=0.02)
    await _next(updates)
    assert await anext(updates) is None  # a quiet tick
    await store.publish(make_update(status="final"))
    rest = [update async for update in updates if update is not None]
    assert [r.status for r in rest] == ["final"]
