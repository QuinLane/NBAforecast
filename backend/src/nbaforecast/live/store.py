"""Redis storage and pub/sub for live games. The only module that knows the Redis keys.

Pub/sub delivers a message to whoever is listening and then forgets it, so the latest state is
also kept as a value. A separate short-lived heartbeat key says that somebody is still checking
the game; when it expires, readers know the numbers are old.
"""

import time
from collections.abc import AsyncGenerator, Callable
from typing import TYPE_CHECKING

from nbaforecast.live.schemas import FINISHED_STATUSES, LiveGameState, LiveWinProb

if TYPE_CHECKING:
    import redis.asyncio as redis

GAMES_KEY = "nbaf:live:games"
KEEP_SECONDS = 12 * 60 * 60  # long enough to still show last night's finals
SUBSCRIBE_TIMEOUT_SECONDS = 5.0
CHECK_SECONDS = 10.0


def _key(game_id: str, suffix: str) -> str:
    return f"nbaf:live:game:{game_id}:{suffix}"


class LiveStore:
    """Latest state per game, plus a channel per game that announces changes.

    Args:
        client: Async Redis client created with ``decode_responses=True``.
        stale_after_seconds: How long a live game may go unchecked before readers call it stale.
        now: Wall clock in seconds (injectable for tests).
    """

    # Quoted: redis.Redis is generic only for type checkers (see api/deps.py).
    def __init__(
        self,
        client: "redis.Redis[str]",
        *,
        stale_after_seconds: int = 45,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._redis = client
        self._stale_after = stale_after_seconds
        self._now = now

    async def publish(self, update: LiveWinProb) -> None:
        """Store ``update`` as the latest state and announce it, in one transaction."""
        game_id = update.game_id
        previous = await self.get(game_id)
        # Time-based, so versions keep going up even if Redis loses the previous value.
        version = max(int(self._now() * 1000), previous.version + 1 if previous else 0)
        payload = update.model_copy(update={"version": version}).model_dump_json()
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.set(_key(game_id, "latest"), payload, ex=KEEP_SECONDS)
            pipe.set(_key(game_id, "heartbeat"), "1", ex=self._stale_after)
            pipe.zadd(GAMES_KEY, {game_id: self._now()})
            pipe.zremrangebyscore(GAMES_KEY, "-inf", self._now() - KEEP_SECONDS)
            pipe.expire(GAMES_KEY, KEEP_SECONDS)
            pipe.publish(_key(game_id, "updates"), payload)
            await pipe.execute()

    async def touch(self, game_id: str) -> bool:
        """Record that the game was checked and has not changed.

        Returns:
            False if Redis no longer has the game, so the caller should publish it again.
        """
        if not await self._redis.expire(_key(game_id, "latest"), KEEP_SECONDS):
            return False
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.set(_key(game_id, "heartbeat"), "1", ex=self._stale_after)
            pipe.zadd(GAMES_KEY, {game_id: self._now()})
            pipe.expire(GAMES_KEY, KEEP_SECONDS)
            await pipe.execute()
        return True

    async def get(self, game_id: str) -> LiveGameState | None:
        """The latest state of one game, or ``None`` if it is unknown."""
        latest, heartbeat = await self._redis.mget(
            _key(game_id, "latest"), _key(game_id, "heartbeat")
        )
        if latest is None:
            return None
        update = LiveWinProb.model_validate_json(latest)
        stale = update.status == "live" and heartbeat is None
        return LiveGameState(**update.model_dump(), stale=stale)

    async def list_games(self) -> list[LiveGameState]:
        """Every known game in tip-off order; games without a start time come last."""
        game_ids = await self._redis.zrange(GAMES_KEY, 0, -1)
        states = [state for game_id in game_ids if (state := await self.get(game_id))]
        return sorted(
            states,
            key=lambda s: (s.start_time is None, s.start_time and s.start_time.timestamp()),
        )

    async def follow(
        self, game_id: str, *, check_seconds: float = CHECK_SECONDS
    ) -> AsyncGenerator[LiveGameState | None]:
        """Yield the latest state, then every change, until the game is over.

        Subscribes *before* reading, so an update landing in between arrives on the channel
        instead of being lost; the version check drops it if the read already returned it.

        Yields ``None`` after ``check_seconds`` without news, so callers can keep their own
        connection alive. That quiet moment is also when staleness is checked, and when an
        update lost to a dropped Redis connection is picked up.
        """
        async with self._redis.pubsub() as pubsub:
            await pubsub.subscribe(_key(game_id, "updates"))
            # subscribe() only sends the command: wait for the confirmation before reading.
            await pubsub.get_message(timeout=SUBSCRIBE_TIMEOUT_SECONDS)

            state = await self.get(game_id)
            if state is not None:
                yield state
            while state is None or state.status not in FINISHED_STATUSES:
                message = await pubsub.get_message(timeout=check_seconds)
                if message is not None and message["type"] != "message":
                    continue  # a re-subscribe confirmation after a dropped connection
                newest: LiveGameState | None
                if message is not None:
                    update = LiveWinProb.model_validate_json(message["data"])
                    newest = LiveGameState(**update.model_dump(), stale=False)
                else:
                    newest = await self.get(game_id)
                if newest is not None and _is_news(state, newest):
                    state = newest
                    yield state
                elif message is None:
                    yield None

    async def clear(self, game_id: str) -> None:
        """Forget a game (before replaying it again)."""
        await self._redis.delete(_key(game_id, "latest"), _key(game_id, "heartbeat"))
        await self._redis.zrem(GAMES_KEY, game_id)


def _is_news(current: LiveGameState | None, newest: LiveGameState) -> bool:
    if current is None or newest.version > current.version:
        return True
    return newest.version == current.version and newest.stale != current.stale
