"""Stats-hub leaderboards service — backend-api.md §3 (Stats hub) + Prompt 5.

Generic per-player season leaderboards: per-game averages across a season's games, computed
straight off ``player_game_stats``. Returns a full statline per player (so the frontend table can
re-sort by any column locally); ``sort`` + ``direction`` decide only the ordering. Kept
deliberately simple (a DB aggregate, no model) — the "interesting" leaderboards (RAPM) have their
own endpoint.
"""

from sqlalchemy import Integer, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nbaforecast.api.schemas.common import Page
from nbaforecast.api.schemas.players import LeaderboardRow
from nbaforecast.storage.models import Game, Player, PlayerGameStats

# Sortable stat → the column averaged. Whitelisted so ``sort`` can't select an arbitrary attribute.
LEADERBOARD_STATS = {
    "pts": PlayerGameStats.pts,
    "reb": PlayerGameStats.reb,
    "ast": PlayerGameStats.ast,
    "stl": PlayerGameStats.stl,
    "blk": PlayerGameStats.blk,
    "fg3m": PlayerGameStats.fg3m,
}


def _f(value: object) -> float | None:
    return None if value is None else float(value)  # type: ignore[arg-type]


async def leaderboard(
    session: AsyncSession,
    *,
    stat: str,
    season: str | None = None,
    direction: str = "desc",
    page: int = 1,
    page_size: int = 25,
) -> Page[LeaderboardRow]:
    """``GET /stats/leaderboards`` — players ranked by per-game average of ``stat``.

    ``direction`` is ``desc`` (default) or ``asc``. Raises ``KeyError`` for an unknown ``stat``
    (router → 400).
    """
    if stat not in LEADERBOARD_STATS:
        raise KeyError(stat)
    sort_expr = func.avg(LEADERBOARD_STATS[stat])
    games_played = func.count(cast(1, Integer))
    base = (
        select(
            PlayerGameStats.player_id,
            Player.full_name,
            games_played.label("games_played"),
            func.avg(PlayerGameStats.min).label("min"),
            func.avg(PlayerGameStats.pts).label("pts"),
            func.avg(PlayerGameStats.reb).label("reb"),
            func.avg(PlayerGameStats.ast).label("ast"),
            func.avg(PlayerGameStats.stl).label("stl"),
            func.avg(PlayerGameStats.blk).label("blk"),
            func.avg(PlayerGameStats.fg3m).label("fg3m"),
        )
        .join(Player, Player.player_id == PlayerGameStats.player_id, isouter=True)
        .join(Game, Game.game_id == PlayerGameStats.game_id)
        .group_by(PlayerGameStats.player_id, Player.full_name)
    )
    if season is not None:
        base = base.where(Game.season == season)

    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()

    ordered = sort_expr.asc() if direction == "asc" else sort_expr.desc()
    paged = base.order_by(ordered).offset((page - 1) * page_size).limit(page_size)
    rows = (await session.execute(paged)).all()
    items = [
        LeaderboardRow(
            player_id=row.player_id,
            full_name=row.full_name,
            games_played=row.games_played,
            min=_f(row.min),
            pts=float(row.pts),
            reb=float(row.reb),
            ast=float(row.ast),
            stl=float(row.stl),
            blk=float(row.blk),
            fg3m=float(row.fg3m),
        )
        for row in rows
    ]
    return Page(items=items, total=total, page=page, page_size=page_size)
