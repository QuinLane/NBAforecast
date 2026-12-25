"""The live poller: feed → win probability → Redis, over and over.

One process checks every game in turn. It publishes only when a game really changed, and renews
the game's heartbeat when it did not, so readers can tell a quiet timeout from a dead poller.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Literal

import pandas as pd
from redis.exceptions import RedisError

from nbaforecast.errors import IngestionError
from nbaforecast.live.feed import FeedGame, FeedRefusedError, FeedUnavailableError, LiveFeed
from nbaforecast.live.schemas import FINISHED_STATUSES, GameStatus, LiveWinProb
from nbaforecast.live.store import LiveStore
from nbaforecast.models.win_probability.timeline import (
    LoadedWinProbabilityModel,
    WinProbabilityPoint,
    win_probability_points,
)

logger = logging.getLogger(__name__)

IDLE_SECONDS = 15 * 60.0  # nothing on, or the feed refused us
WARM_UP_SECONDS = 60.0  # tip-off is close
MAX_BACKOFF_SECONDS = 5 * 60.0
# A game that seems to go backwards is usually an old cached file; this many checks in a row
# saying the same thing make it a real correction.
CHECKS_TO_ACCEPT_A_CORRECTION = 3

_PROGRESS: dict[GameStatus, int] = {"scheduled": 0, "live": 1, "final": 2, "postponed": 2}


def next_delay(games: list[FeedGame], *, now: datetime, poll_seconds: float) -> float:
    """Seconds to wait after a successful cycle, from what the scoreboard says."""
    if any(game.status == "live" for game in games):
        return poll_seconds
    waits = [
        (game.start_time - now - timedelta(seconds=IDLE_SECONDS)).total_seconds()
        for game in games
        if game.status == "scheduled" and game.start_time is not None
    ]
    return min(max(min(waits, default=IDLE_SECONDS), WARM_UP_SECONDS), IDLE_SECONDS)


def failure_delay(error: Exception, *, failures: int, poll_seconds: float) -> float:
    """Seconds to wait after the ``failures``-th failed cycle in a row."""
    if isinstance(error, FeedRefusedError):
        return IDLE_SECONDS
    # Capping the exponent too: a float overflows after days of failures.
    backoff = min(poll_seconds * 2.0 ** min(failures, 30), MAX_BACKOFF_SECONDS)
    asked = error.retry_after if isinstance(error, FeedUnavailableError) else None
    return max(backoff, asked or 0.0)


class LivePoller:
    """Checks every game on the feed and publishes what changed.

    Args:
        feed: Where games come from.
        store: Where updates go.
        model: The fitted in-game win-probability head.
        mode: ``"replay"`` marks every update as a replay of a finished game.
        poll_seconds: Wait between cycles while a game is on.
        now: Wall clock (injectable for tests).
        sleep: Async sleep (injectable for tests).
    """

    def __init__(
        self,
        feed: LiveFeed,
        store: LiveStore,
        model: LoadedWinProbabilityModel,
        *,
        mode: Literal["live", "replay"] = "live",
        poll_seconds: float = 10.0,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._feed = feed
        self._store = store
        self._model = model
        self._mode = mode
        self._poll_seconds = poll_seconds
        self._now = now
        self._sleep = sleep
        self._last: dict[str, LiveWinProb] = {}
        self._backwards: dict[str, int] = {}

    async def run(self, *, until_final: bool = False) -> None:
        """Poll until cancelled, or until every game is over when ``until_final`` is set."""
        failures = 0
        while True:
            try:
                games = await self.run_once()
            except (IngestionError, RedisError) as exc:
                failures += 1
                delay = failure_delay(exc, failures=failures, poll_seconds=self._poll_seconds)
                logger.warning("live cycle failed (%s); next try in %.0fs", exc, delay)
            else:
                failures = 0
                if until_final and all(game.status in FINISHED_STATUSES for game in games):
                    return
                delay = next_delay(games, now=self._now(), poll_seconds=self._poll_seconds)
            await self._sleep(delay)

    async def run_once(self) -> list[FeedGame]:
        """Check every game once.

        One failing game does not stop the others, but the first such error is raised at the end
        so the caller backs off. A refusal stops the cycle at once.
        """
        games = await self._feed.games()
        first_error: IngestionError | None = None
        for game in games:
            try:
                await self._check(game)
            except FeedRefusedError:
                raise
            except IngestionError as exc:
                logger.warning("could not update game %s: %s", game.game_id, exc)
                first_error = first_error or exc
        if first_error is not None:
            raise first_error
        return games

    async def _check(self, game: FeedGame) -> None:
        previous = self._last.get(game.game_id) or await self._store.get(game.game_id)
        update = await self._build(game)
        if update is not None and self._is_change(previous, update):
            await self._publish(update)
        elif previous is not None and not await self._store.touch(game.game_id):
            await self._publish(previous)  # Redis lost it

    async def _publish(self, update: LiveWinProb) -> None:
        await self._store.publish(update)
        self._last[update.game_id] = update

    async def _build(self, game: FeedGame) -> LiveWinProb | None:
        """The game's state now, or ``None`` if the feed contradicts itself."""
        point: WinProbabilityPoint | None = None
        seen_at = self._now()
        if game.status == "final":
            if game.home_score == game.away_score:
                logger.warning("game %s is final but tied; ignoring", game.game_id)
                return None
            point = _final_point(game)
        elif game.status == "live":
            events = await self._feed.play_by_play(game.game_id)
            seen_at = self._now()  # before scoring, so the measured delay includes the model
            games_row = pd.DataFrame(
                [
                    {
                        "game_id": game.game_id,
                        "game_date": game.game_date,
                        "season_start_year": game.season_start_year,
                    }
                ]
            )
            points = win_probability_points(self._model, games_row, events, last_only=True)
            point = points[0] if points else None
        return LiveWinProb(
            game_id=game.game_id,
            mode=self._mode,
            status=game.status,
            status_text=game.status_text,
            start_time=game.start_time,
            home_team=game.home_team,
            away_team=game.away_team,
            point=point,
            seen_at=seen_at,
        )

    def _is_change(self, previous: LiveWinProb | None, update: LiveWinProb) -> bool:
        if previous is None:
            return True
        if _content(previous) == _content(update):
            self._backwards.pop(update.game_id, None)
            return False
        if _progress(update) < _progress(previous):
            seen = self._backwards.get(update.game_id, 0) + 1
            self._backwards[update.game_id] = seen
            if seen < CHECKS_TO_ACCEPT_A_CORRECTION:
                return False
        self._backwards.pop(update.game_id, None)
        return True


def _final_point(game: FeedGame) -> WinProbabilityPoint:
    """The result: 1 or 0 from the score, with no drivers because nothing is predicted."""
    return WinProbabilityPoint(
        event_num=0,
        period=game.period,
        clock="0:00",
        seconds_remaining=0,
        home_score=game.home_score,
        away_score=game.away_score,
        home_win_prob=1.0 if game.home_score > game.away_score else 0.0,
        description=None,
        drivers=[],
    )


def _content(update: LiveWinProb) -> dict[str, object]:
    """What makes two updates different to a viewer.

    ``status_text`` is left out: it repeats the clock, which the scoreboard moves on its own.
    """
    return update.model_dump(
        include={"mode", "status", "start_time", "home_team", "away_team", "point"}
    )


def _progress(update: LiveWinProb) -> tuple[int, int, int]:
    """How far the game has got; it should never decrease."""
    if update.point is None:
        return (_PROGRESS[update.status], 0, 0)
    return (
        _PROGRESS[update.status],
        update.point.period,
        -update.point.seconds_remaining,
    )
