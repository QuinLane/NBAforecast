"""Where live games come from: the feed interface and the NBA's public live files.

Any feed answers two questions: which games are on today, and what has happened in one of them.
Play-by-play comes back in the stored ``play_by_play`` column names, so the feature builder used
in training reads it unchanged.

The payload shapes follow the examples documented in ``nba_api`` (``nba_api/live/nba/endpoints``).
The real feed refused a plain request while this was being built (see
plans/live-system-build.md §1), so these parsers have not been run on a payload we fetched.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol

import httpx
import pandas as pd

from nbaforecast.errors import IngestionError, TransientIngestionError
from nbaforecast.ingestion.parse import parse_live_clock
from nbaforecast.live.schemas import GameStatus, LiveTeam

JsonDict = dict[str, Any]

NBA_LIVE_BASE_URL = "https://cdn.nba.com/static/json/liveData"
USER_AGENT = "nbaforecast-live/0.1"
REQUEST_TIMEOUT_SECONDS = 10.0
REQUEST_GAP_SECONDS = 0.5

_STATUS_BY_CODE: dict[int, GameStatus] = {1: "scheduled", 2: "live", 3: "final"}


class FeedUnavailableError(TransientIngestionError):
    """The feed failed in a way that may pass: timeout, 429, 5xx.

    Attributes:
        retry_after: Seconds the server asked us to wait, if it said so.
    """

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class FeedRefusedError(IngestionError):
    """The feed does not want to serve us (401/403). Asking again soon is not the answer."""


@dataclass(slots=True, frozen=True)
class FeedGame:
    """One game on today's scoreboard."""

    game_id: str
    game_date: date
    season_start_year: int
    status: GameStatus
    status_text: str
    start_time: datetime | None
    home_team: LiveTeam
    away_team: LiveTeam
    home_score: int
    away_score: int
    period: int


class LiveFeed(Protocol):
    """A source of games; real (:class:`NbaLiveFeed`) or replayed (``live/replay.py``)."""

    async def games(self) -> list[FeedGame]: ...

    async def play_by_play(self, game_id: str) -> pd.DataFrame: ...


def _status(game: JsonDict) -> GameStatus:
    # Postponed games have no status code of their own that we know of, only the text.
    if str(game["gameStatusText"]).strip().upper().startswith(("PPD", "POSTPONED")):
        return "postponed"
    return _STATUS_BY_CODE[int(game["gameStatus"])]


def _team(team: JsonDict) -> LiveTeam:
    return LiveTeam(
        team_id=int(team["teamId"]),
        abbreviation=str(team["teamTricode"]),
        full_name=f"{team['teamCity']} {team['teamName']}".strip(),
    )


def parse_scoreboard(payload: JsonDict) -> list[FeedGame]:
    """``todaysScoreboard_00.json`` → today's games."""
    scoreboard = payload["scoreboard"]
    return [
        FeedGame(
            game_id=str(game["gameId"]),
            game_date=date.fromisoformat(scoreboard["gameDate"]),
            # Game ids carry the season: 0022500001 is a 2025-26 game.
            season_start_year=2000 + int(str(game["gameId"])[3:5]),
            status=_status(game),
            status_text=str(game["gameStatusText"]).strip(),
            start_time=(
                datetime.fromisoformat(game["gameTimeUTC"]) if game.get("gameTimeUTC") else None
            ),
            home_team=_team(game["homeTeam"]),
            away_team=_team(game["awayTeam"]),
            home_score=int(game["homeTeam"]["score"]),
            away_score=int(game["awayTeam"]["score"]),
            period=int(game["period"]),
        )
        for game in scoreboard["games"]
    ]


def parse_live_play_by_play(payload: JsonDict) -> pd.DataFrame:
    """``playbyplay_{game_id}.json`` → events in the stored ``play_by_play`` column names.

    ``orderNumber`` gives an event's place in the game and becomes ``event_num``; the feed inserts
    late events in the middle, so list order is not reliable. ``actionNumber`` identifies an
    event: if one appears twice, the later row wins.
    """
    game = payload["game"]
    by_action: dict[int, JsonDict] = {}
    for action in game["actions"]:
        pc_time, seconds_remaining = parse_live_clock(action.get("clock"))
        by_action[int(action["actionNumber"])] = {
            "game_id": str(game["gameId"]),
            "event_num": int(action["orderNumber"]),
            "period": int(action["period"]),
            "pc_time": pc_time,
            "seconds_remaining_period": seconds_remaining,
            "home_score": _score(action.get("scoreHome")),
            "away_score": _score(action.get("scoreAway")),
            "description": action.get("description") or None,
        }
    columns = [
        "game_id",
        "event_num",
        "period",
        "pc_time",
        "seconds_remaining_period",
        "home_score",
        "away_score",
        "description",
    ]
    events = pd.DataFrame(list(by_action.values()), columns=columns)
    return events.sort_values("event_num").reset_index(drop=True)


def _score(value: Any) -> int | None:
    return None if value in (None, "") else int(value)


class NbaLiveFeed:
    """The NBA's public live files, read slowly and honestly.

    One request at a time with a pause between them, ``If-None-Match`` whenever the server gave an
    ``ETag``, and our own name in ``User-Agent``. A refusal is raised, never worked around.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._sleep = sleep
        self._cache: dict[str, tuple[str, JsonDict]] = {}  # path → (ETag, payload)
        self._requested = False

    async def games(self) -> list[FeedGame]:
        """Today's games."""
        payload = await self._get("scoreboard/todaysScoreboard_00.json")
        try:
            return parse_scoreboard(payload)
        except (KeyError, TypeError, ValueError) as exc:
            raise IngestionError(f"unexpected scoreboard payload: {exc!r}") from exc

    async def play_by_play(self, game_id: str) -> pd.DataFrame:
        """Everything that has happened so far in one game."""
        payload = await self._get(f"playbyplay/playbyplay_{game_id}.json")
        try:
            return parse_live_play_by_play(payload)
        except (KeyError, TypeError, ValueError) as exc:
            raise IngestionError(f"unexpected play-by-play for {game_id}: {exc!r}") from exc

    async def _get(self, path: str) -> JsonDict:
        if self._requested:
            await self._sleep(REQUEST_GAP_SECONDS)
        self._requested = True

        cached = self._cache.get(path)
        headers = {"User-Agent": USER_AGENT}
        if cached is not None:
            headers["If-None-Match"] = cached[0]
        try:
            response = await self._client.get(
                f"{NBA_LIVE_BASE_URL}/{path}", headers=headers, timeout=REQUEST_TIMEOUT_SECONDS
            )
        except httpx.TransportError as exc:
            raise FeedUnavailableError(f"{path}: {exc!r}") from exc

        status = response.status_code
        if status == httpx.codes.NOT_MODIFIED and cached is not None:
            return cached[1]
        if status in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
            raise FeedRefusedError(f"{path}: HTTP {status}")
        if status != httpx.codes.OK:
            raise FeedUnavailableError(f"{path}: HTTP {status}", retry_after=_retry_after(response))
        try:
            payload: JsonDict = response.json()
        except ValueError as exc:
            raise FeedUnavailableError(f"{path}: not JSON") from exc
        if etag := response.headers.get("ETag"):
            self._cache[path] = (etag, payload)
        return payload


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After", "")
    return float(value) if value.isdigit() else None
