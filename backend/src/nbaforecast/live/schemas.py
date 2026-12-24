"""The live update: what the poller stores and publishes, and what the API returns."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from nbaforecast.models.win_probability.timeline import WinProbabilityPoint

GameStatus = Literal["scheduled", "live", "final", "postponed"]
FINISHED_STATUSES: frozenset[GameStatus] = frozenset({"final", "postponed"})


class LiveTeam(BaseModel):
    """Team identity carried in the update: today's games are not in Postgres yet."""

    team_id: int
    abbreviation: str
    full_name: str


class LiveWinProb(BaseModel):
    """The latest known state of one game."""

    game_id: str
    mode: Literal["live", "replay"]
    status: GameStatus
    status_text: str  # the feed's own wording, e.g. "Q4 2:10" or "7:30 pm ET"
    start_time: datetime | None
    home_team: LiveTeam
    away_team: LiveTeam
    point: WinProbabilityPoint | None  # None before the first event
    seen_at: datetime  # when the poller received the feed data behind this update
    version: int = 0  # only goes up for a given game; set by LiveStore.publish


class LiveGameState(LiveWinProb):
    """A live update as a reader sees it."""

    stale: bool  # a live game nobody has checked recently: the poller or its feed is down


class LiveGames(BaseModel):
    """``GET /live/games``: every game the poller knows about, in tip-off order."""

    games: list[LiveGameState]
