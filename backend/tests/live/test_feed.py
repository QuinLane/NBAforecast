"""The NBA live feed client: payload parsing and politeness, over a mock transport."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest
from nbaforecast.errors import IngestionError
from nbaforecast.features.game_state import build_game_state_features
from nbaforecast.live.feed import (
    FeedRefusedError,
    FeedUnavailableError,
    NbaLiveFeed,
    parse_live_play_by_play,
    parse_scoreboard,
)

from tests.live._support import GAME_ID, games_row

Handler = Callable[[httpx.Request], httpx.Response]


def _scoreboard(**changes: Any) -> dict[str, Any]:
    """Field names and types as documented in ``nba_api/live/nba/endpoints/scoreboard.py``."""
    game = {
        "gameId": GAME_ID,
        "gameStatus": 2,
        "gameStatusText": "Q4 2:10 ",
        "period": 4,
        "gameClock": "PT02M10.00S",
        "gameTimeUTC": "2025-10-21T23:30:00Z",
        "homeTeam": {
            "teamId": 1610612760,
            "teamCity": "Oklahoma City",
            "teamName": "Thunder",
            "teamTricode": "OKC",
            "score": 101,
        },
        "awayTeam": {
            "teamId": 1610612745,
            "teamCity": "Houston",
            "teamName": "Rockets",
            "teamTricode": "HOU",
            "score": 99,
        },
        **changes,
    }
    return {"scoreboard": {"gameDate": "2025-10-21", "games": [game]}}


def _action(number: int, order: int, clock: str, home: str, away: str) -> dict[str, Any]:
    """As documented in ``nba_api/live/nba/endpoints/playbyplay.py`` (used fields only)."""
    return {
        "actionNumber": number,
        "orderNumber": order,
        "clock": clock,
        "period": 1,
        "scoreHome": home,
        "scoreAway": away,
        "description": f"action {number}",
    }


def _play_by_play(*actions: dict[str, Any]) -> dict[str, Any]:
    return {"game": {"gameId": GAME_ID, "actions": list(actions)}}


def test_scoreboard_becomes_feed_games() -> None:
    [game] = parse_scoreboard(_scoreboard())
    assert game.status == "live"
    assert game.status_text == "Q4 2:10"
    assert game.start_time == datetime(2025, 10, 21, 23, 30, tzinfo=UTC)
    assert (game.game_date, game.season_start_year) == (date(2025, 10, 21), 2025)
    assert game.home_team.full_name == "Oklahoma City Thunder"
    assert (game.home_score, game.away_score) == (101, 99)


@pytest.mark.parametrize(
    ("code", "text", "expected"),
    [
        (1, "7:30 pm ET", "scheduled"),
        (3, "Final/OT", "final"),
        (1, "PPD", "postponed"),
        (1, "Postponed", "postponed"),
    ],
)
def test_game_status(code: int, text: str, expected: str) -> None:
    [game] = parse_scoreboard(_scoreboard(gameStatus=code, gameStatusText=text))
    assert game.status == expected


def test_play_by_play_is_ordered_and_deduplicated() -> None:
    events = parse_live_play_by_play(
        _play_by_play(
            _action(4, 40000, "PT11M58.00S", "0", "0"),
            _action(9, 90000, "PT11M20.00S", "2", "3"),
            _action(7, 70000, "PT11M36.00S", "3", "0"),
            _action(7, 70000, "PT11M36.00S", "2", "0"),  # corrected: a two, not a three
        )
    )
    assert events["event_num"].tolist() == [40000, 70000, 90000]
    assert events["home_score"].tolist() == [0, 2, 2]


def test_live_events_feed_the_training_feature_builder() -> None:
    events = parse_live_play_by_play(_play_by_play(_action(4, 40000, "PT11M58.00S", "5", "2")))
    [row] = build_game_state_features(games_row(), events).to_dict("records")
    assert (row["score_margin"], row["seconds_remaining"], row["period"]) == (3.0, 2878.0, 1.0)


def test_empty_play_by_play_keeps_its_columns() -> None:
    events = parse_live_play_by_play(_play_by_play())
    assert build_game_state_features(games_row(), events).empty


class FakeSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def _feed(handler: Handler, sleep: FakeSleep | None = None) -> NbaLiveFeed:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return NbaLiveFeed(client, sleep=sleep or FakeSleep())


async def test_unchanged_file_is_not_downloaded_again() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.headers.get("If-None-Match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, json=_scoreboard(), headers={"ETag": '"v1"'})

    sleep = FakeSleep()
    feed = _feed(handler, sleep)
    assert await feed.games() == await feed.games()
    assert "If-None-Match" not in requests[0].headers
    assert requests[1].headers["If-None-Match"] == '"v1"'
    assert requests[0].headers["User-Agent"].startswith("nbaforecast")
    assert sleep.calls == [0.5]  # a pause between requests, none before the first


@pytest.mark.parametrize("status", [401, 403])
async def test_refusal_is_raised_after_one_request(status: int) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status)

    with pytest.raises(FeedRefusedError):
        await _feed(handler).games()
    assert len(requests) == 1


async def test_rate_limit_carries_the_requested_wait() -> None:
    feed = _feed(lambda _: httpx.Response(429, headers={"Retry-After": "120"}))
    with pytest.raises(FeedUnavailableError) as raised:
        await feed.games()
    assert raised.value.retry_after == 120


async def test_timeout_is_temporary() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(FeedUnavailableError):
        await _feed(handler).games()


async def test_unexpected_payload_is_an_ingestion_error() -> None:
    with pytest.raises(IngestionError):
        await _feed(lambda _: httpx.Response(200, json={"surprise": True})).games()
