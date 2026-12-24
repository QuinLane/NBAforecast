"""Replays a finished game as if it were live, for demos and tests when no game is on.

:class:`ReplayFeed` is an ordinary feed, so a replay takes the same path as a real game: poller,
model, Redis, stream, browser.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy.ext.asyncio import AsyncSession

from nbaforecast.features.game_state import has_game_state
from nbaforecast.ingestion.parse import parse_play_by_play
from nbaforecast.live.feed import FeedGame
from nbaforecast.live.schemas import GameStatus, LiveTeam
from nbaforecast.models.win_probability.timeline import format_clock, format_feature
from nbaforecast.storage.models import Game, PlayByPlay, Team
from nbaforecast.storage.repositories import load_table_as_dataframe


class ReplayFeed:
    """One finished game that advances by one event every time the scoreboard is read.

    Args:
        play_by_play: The whole game in the stored ``play_by_play`` columns.
        home_team: Home team identity.
        away_team: Away team identity.
        game_date: The day the game was played.
    """

    def __init__(
        self,
        play_by_play: pd.DataFrame,
        *,
        home_team: LiveTeam,
        away_team: LiveTeam,
        game_date: date,
        season_start_year: int,
    ) -> None:
        events = play_by_play[has_game_state(play_by_play)].sort_values("event_num")
        if events.empty:
            raise ValueError("nothing to replay: no event has both a score and a clock")
        self._events = events.reset_index(drop=True)
        self._home_team = home_team
        self._away_team = away_team
        self._game_date = game_date
        self._season_start_year = season_start_year
        self._shown = 0

    @property
    def game_id(self) -> str:
        return str(self._events["game_id"].iloc[0])

    async def games(self) -> list[FeedGame]:
        """The scoreboard one event later; final once every event has been shown."""
        status: GameStatus = "live" if self._shown < len(self._events) else "final"
        self._shown = min(self._shown + 1, len(self._events))
        event = self._events.iloc[self._shown - 1]
        clock = format_clock(event["seconds_remaining_period"])
        return [
            FeedGame(
                game_id=self.game_id,
                game_date=self._game_date,
                season_start_year=self._season_start_year,
                status=status,
                status_text=(
                    "Final"
                    if status == "final"
                    else f"{format_feature('period', event['period'])} {clock}"
                ),
                start_time=None,
                home_team=self._home_team,
                away_team=self._away_team,
                home_score=int(event["home_score"]),
                away_score=int(event["away_score"]),
                period=int(event["period"]),
            )
        ]

    async def play_by_play(self, game_id: str) -> pd.DataFrame:
        """Every event shown so far."""
        return self._events.head(self._shown)


async def replay_from_database(session: AsyncSession, game_id: str) -> ReplayFeed:
    """A replay of a game already in Postgres.

    Raises:
        ValueError: If the game or its play-by-play is not stored.
    """
    game = await session.get(Game, game_id)
    if game is None:
        raise ValueError(f"game {game_id} is not in the database")
    events = await load_table_as_dataframe(
        session, PlayByPlay, where=[PlayByPlay.game_id == game_id]
    )
    if events.empty:
        raise ValueError(f"game {game_id} has no stored play-by-play")
    return ReplayFeed(
        events,
        home_team=await _stored_team(session, game.home_team_id),
        away_team=await _stored_team(session, game.away_team_id),
        game_date=game.game_date,
        season_start_year=game.season_start_year,
    )


async def _stored_team(session: AsyncSession, team_id: int) -> LiveTeam:
    team = await session.get_one(Team, team_id)
    return LiveTeam(team_id=team_id, abbreviation=team.abbreviation, full_name=team.full_name)


def replay_from_file(path: Path) -> ReplayFeed:
    """A replay of a saved ``PlayByPlayV3`` payload, such as ``tests/fixtures/pbp.json``."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    game_id = str(payload["game"]["gameId"])
    return ReplayFeed(
        parse_play_by_play(payload),
        home_team=_team_from_actions(payload, "h"),
        away_team=_team_from_actions(payload, "v"),
        # The payload has no date. It is not a model input, so today's is harmless.
        game_date=datetime.now(UTC).date(),
        season_start_year=2000 + int(game_id[3:5]),
    )


def _team_from_actions(payload: dict[str, Any], location: str) -> LiveTeam:
    for action in payload["game"]["actions"]:
        if action.get("location") == location:
            tricode = str(action["teamTricode"])
            return LiveTeam(team_id=int(action["teamId"]), abbreviation=tricode, full_name=tricode)
    raise ValueError(f"no action by the {'home' if location == 'h' else 'away'} team")
