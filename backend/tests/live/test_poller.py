"""The poller against a scripted feed and a fake Redis."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from nbaforecast.live.feed import FeedGame, FeedRefusedError, FeedUnavailableError
from nbaforecast.live.poller import LivePoller, failure_delay, next_delay
from nbaforecast.live.replay import ReplayFeed, replay_from_file
from nbaforecast.live.schemas import GameStatus, LiveGameState
from nbaforecast.live.store import LiveStore
from nbaforecast.models.win_probability.timeline import win_probability_points
from redis.exceptions import ConnectionError as RedisConnectionError

from tests.live._support import GAME_ID, fitted_model, games_row, synthetic_play_by_play
from tests.live.conftest import AWAY, HOME

NOW = datetime(2025, 10, 21, 20, 0, tzinfo=UTC)
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _game(
    status: GameStatus = "live",
    *,
    game_id: str = GAME_ID,
    home: int = 0,
    away: int = 0,
    start_time: datetime | None = None,
) -> FeedGame:
    return FeedGame(
        game_id=game_id,
        game_date=date(2025, 10, 21),
        season_start_year=2025,
        status=status,
        status_text=status,
        start_time=start_time,
        home_team=HOME,
        away_team=AWAY,
        home_score=home,
        away_score=away,
        period=4,
    )


def _events(*states: tuple[int, int, int, int]) -> pd.DataFrame:
    """Events from ``(period, seconds left, home, away)``."""
    return pd.DataFrame(
        [
            {
                "game_id": GAME_ID,
                "event_num": number,
                "period": period,
                "seconds_remaining_period": seconds,
                "home_score": home,
                "away_score": away,
                "description": "play",
            }
            for number, (period, seconds, home, away) in enumerate(states, start=1)
        ]
    )


class ScriptedFeed:
    """Returns whatever the test last assigned; an exception is raised instead."""

    def __init__(self) -> None:
        self.scoreboard: list[FeedGame] | Exception = [_game()]
        self.events: dict[str, pd.DataFrame | Exception] = {GAME_ID: _events((1, 700, 2, 0))}
        self.asked_for: list[str] = []

    async def games(self) -> list[FeedGame]:
        if isinstance(self.scoreboard, Exception):
            raise self.scoreboard
        return self.scoreboard

    async def play_by_play(self, game_id: str) -> pd.DataFrame:
        self.asked_for.append(game_id)
        events = self.events[game_id]
        if isinstance(events, Exception):
            raise events
        return events


class RecordingStore(LiveStore):
    """Remembers what was published, in order."""

    def __init__(self, client: Any) -> None:
        super().__init__(client)
        self.published: list[LiveGameState] = []

    async def publish(self, update: Any) -> None:
        await super().publish(update)
        state = await self.get(update.game_id)
        assert state is not None
        self.published.append(state)

    @property
    def scores(self) -> list[int]:
        return [s.point.home_score for s in self.published if s.point]


@pytest.fixture
def recording(redis_client: Any) -> RecordingStore:
    return RecordingStore(redis_client)


@pytest.fixture
def feed() -> ScriptedFeed:
    return ScriptedFeed()


@pytest.fixture
def poller(feed: ScriptedFeed, recording: RecordingStore) -> LivePoller:
    return LivePoller(feed, recording, fitted_model(), now=lambda: NOW)


async def test_publishes_only_when_the_game_changes(
    poller: LivePoller, feed: ScriptedFeed, recording: RecordingStore
) -> None:
    await poller.run_once()
    await poller.run_once()
    feed.events[GAME_ID] = _events((1, 700, 2, 0), (1, 680, 5, 0))
    await poller.run_once()
    assert recording.scores == [2, 5]


async def test_seen_at_is_when_the_feed_answered_not_when_scoring_finished(
    feed: ScriptedFeed, recording: RecordingStore
) -> None:
    clock = [NOW]

    class SlowModel:
        model = fitted_model().model

        def predict(self, features: pd.DataFrame) -> pd.Series:
            clock[0] += timedelta(seconds=2)
            return fitted_model().predict(features)

    await LivePoller(feed, recording, SlowModel(), now=lambda: clock[0]).run_once()
    assert recording.published[0].seen_at == NOW


async def test_an_unchanged_game_is_still_marked_as_checked(
    poller: LivePoller, recording: RecordingStore, redis_client: Any
) -> None:
    await poller.run_once()
    await redis_client.delete(f"nbaf:live:game:{GAME_ID}:heartbeat")
    await poller.run_once()
    state = await recording.get(GAME_ID)
    assert state is not None
    assert state.stale is False


async def test_restarted_poller_does_not_republish(
    poller: LivePoller, feed: ScriptedFeed, recording: RecordingStore
) -> None:
    await poller.run_once()
    await LivePoller(feed, recording, fitted_model(), now=lambda: NOW).run_once()
    assert len(recording.published) == 1


async def test_republishes_after_redis_loses_its_data(
    poller: LivePoller, recording: RecordingStore, redis_client: Any
) -> None:
    await poller.run_once()
    await redis_client.flushall()
    await poller.run_once()
    assert recording.scores == [2, 2]


async def test_one_old_file_is_ignored_but_a_lasting_correction_is_accepted(
    poller: LivePoller, feed: ScriptedFeed, recording: RecordingStore
) -> None:
    newer, older = _events((1, 600, 8, 0)), _events((1, 700, 2, 0))
    feed.events[GAME_ID] = newer
    await poller.run_once()
    feed.events[GAME_ID] = older
    await poller.run_once()
    feed.events[GAME_ID] = newer
    await poller.run_once()
    assert recording.scores == [8]

    feed.events[GAME_ID] = older
    for _ in range(3):
        await poller.run_once()
    assert recording.scores == [8, 2]


async def test_overtime_moves_forward_even_though_time_left_goes_up(
    poller: LivePoller, feed: ScriptedFeed, recording: RecordingStore
) -> None:
    feed.events[GAME_ID] = _events((4, 0, 100, 100))
    await poller.run_once()
    feed.events[GAME_ID] = _events((4, 0, 100, 100), (5, 300, 100, 100))
    await poller.run_once()
    last = recording.published[-1].point
    assert last is not None
    assert (last.period, last.clock, last.seconds_remaining) == (5, "5:00", 300)


@pytest.mark.parametrize(("home", "away", "expected"), [(101, 99, 1.0), (99, 101, 0.0)])
async def test_final_is_the_result_and_needs_no_play_by_play(
    poller: LivePoller,
    feed: ScriptedFeed,
    recording: RecordingStore,
    home: int,
    away: int,
    expected: float,
) -> None:
    feed.scoreboard = [_game("final", home=home, away=away)]
    await poller.run_once()
    [state] = recording.published
    assert state.point is not None
    assert state.point.home_win_prob == expected
    assert feed.asked_for == []


async def test_tied_final_is_ignored(
    poller: LivePoller, feed: ScriptedFeed, recording: RecordingStore
) -> None:
    feed.scoreboard = [_game("final", home=99, away=99)]
    await poller.run_once()
    assert recording.published == []


@pytest.mark.parametrize("status", ["scheduled", "postponed"])
async def test_game_without_play_has_no_probability(
    poller: LivePoller, feed: ScriptedFeed, recording: RecordingStore, status: GameStatus
) -> None:
    feed.scoreboard = [_game(status)]
    await poller.run_once()
    [state] = recording.published
    assert (state.status, state.point) == (status, None)
    assert feed.asked_for == []


async def test_one_failing_game_does_not_stop_the_others(
    poller: LivePoller, feed: ScriptedFeed, recording: RecordingStore
) -> None:
    feed.scoreboard = [_game(game_id="broken"), _game()]
    feed.events["broken"] = FeedUnavailableError("HTTP 500")
    with pytest.raises(FeedUnavailableError):
        await poller.run_once()
    assert [s.game_id for s in recording.published] == [GAME_ID]


async def test_a_refusal_stops_the_cycle(poller: LivePoller, feed: ScriptedFeed) -> None:
    feed.scoreboard = [_game(game_id="first"), _game()]
    feed.events["first"] = FeedRefusedError("HTTP 403")
    with pytest.raises(FeedRefusedError):
        await poller.run_once()
    assert feed.asked_for == ["first"]


def test_next_delay_follows_the_schedule() -> None:
    def delay(*games: FeedGame) -> float:
        return next_delay(list(games), now=NOW, poll_seconds=10)

    def tips_in(minutes: int) -> FeedGame:
        return _game("scheduled", start_time=NOW + timedelta(minutes=minutes))

    assert delay(tips_in(300), _game("live")) == 10
    assert delay(tips_in(5)) == 60
    assert delay(tips_in(-5)) == 60  # overdue
    assert delay(tips_in(20), tips_in(300)) == 5 * 60
    assert delay(tips_in(300)) == 15 * 60
    assert delay(_game("final")) == delay() == 15 * 60


def test_failure_delay_backs_off() -> None:
    def delay(error: Exception, failures: int) -> float:
        return failure_delay(error, failures=failures, poll_seconds=10)

    error = FeedUnavailableError("HTTP 500")
    assert [delay(error, n) for n in (1, 2, 3, 10, 5000)] == [20, 40, 80, 300, 300]
    assert delay(FeedUnavailableError("HTTP 429", retry_after=600), 1) == 600
    assert delay(FeedRefusedError("HTTP 403"), 1) == 15 * 60


async def test_run_survives_feed_and_redis_errors(
    feed: ScriptedFeed, recording: RecordingStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    delays: list[float] = []

    async def sleep(seconds: float) -> None:
        delays.append(seconds)
        if len(delays) == 1:  # after the feed error: Redis fails next
            feed.scoreboard = [_game()]
            monkeypatch.setattr(recording, "get", _redis_down)
        else:
            monkeypatch.undo()
            feed.scoreboard = [_game("final", home=3, away=1)]

    async def _redis_down(game_id: str) -> None:
        raise RedisConnectionError("refused")

    feed.scoreboard = FeedUnavailableError("HTTP 500")
    poller = LivePoller(feed, recording, fitted_model(), now=lambda: NOW, sleep=sleep)
    await poller.run(until_final=True)
    assert delays == [20, 40]
    assert [s.status for s in recording.published] == ["final"]


async def _no_sleep(seconds: float) -> None:
    return None


async def test_replayed_overtime_game_matches_the_stored_timeline(
    recording: RecordingStore,
) -> None:
    """The live path and the finished-game endpoint must show the same curve."""
    events = synthetic_play_by_play(overtime=True)
    replay = ReplayFeed(
        events,
        home_team=HOME,
        away_team=AWAY,
        game_date=date(2025, 10, 21),
        season_start_year=2025,
    )
    await LivePoller(replay, recording, fitted_model(), mode="replay", sleep=_no_sleep).run(
        until_final=True
    )

    *played, final = recording.published
    assert [s.point for s in played] == win_probability_points(fitted_model(), games_row(), events)
    assert {s.mode for s in recording.published} == {"replay"}
    assert final.status == "final"
    assert final.point is not None
    assert final.point.home_win_prob == 1.0
    versions = [s.version for s in recording.published]
    assert versions == sorted(set(versions))


async def test_replay_from_a_saved_payload(recording: RecordingStore) -> None:
    replay = replay_from_file(FIXTURES / "pbp.json")
    await LivePoller(replay, recording, fitted_model(), mode="replay", sleep=_no_sleep).run(
        until_final=True
    )
    first = recording.published[0]
    assert (first.home_team.abbreviation, first.away_team.abbreviation) == ("OKC", "HOU")
    assert recording.scores == [0, 2, 3, 3, 5, 5]
