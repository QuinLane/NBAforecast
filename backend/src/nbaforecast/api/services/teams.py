"""Teams service — backend-api.md §3 (Teams). Pure DB reads over the ``teams`` reference table."""

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nbaforecast.api.schemas.common import Page
from nbaforecast.api.schemas.players import (
    HeadToHead,
    PlayerSummary,
    TeamProfile,
    TeamSeasonStats,
    TeamSummary,
)
from nbaforecast.api.services import games as games_service
from nbaforecast.storage.models import (
    FeatureTeamGame,
    Game,
    Player,
    PlayerGameStats,
    Team,
)

RECENT_GAMES = 10


def _to_summary(team: Team) -> TeamSummary:
    return TeamSummary(
        team_id=team.team_id,
        abbreviation=team.abbreviation,
        full_name=team.full_name,
        conference=team.conference,
        division=team.division,
    )


def _team_won(game: Game, team_id: int) -> bool | None:
    """Whether ``team_id`` won ``game``; ``None`` when the game has no final score."""
    if game.home_score is None or game.away_score is None:
        return None
    home_won = game.home_score > game.away_score
    return home_won if game.home_team_id == team_id else not home_won


def _dec(value: object) -> float | None:
    return None if value is None else float(value)  # type: ignore[arg-type]


async def _available_seasons(session: AsyncSession, team_id: int) -> list[str]:
    """Every season this team has games in, most recent first (drives the season selector)."""
    rows = (
        await session.execute(
            select(distinct(Game.season))
            .where((Game.home_team_id == team_id) | (Game.away_team_id == team_id))
            .order_by(Game.season.desc())
        )
    ).scalars().all()
    return list(rows)


async def _current_roster(
    session: AsyncSession, team_id: int, *, season: str | None
) -> list[Player]:
    """Players whose most recent game *in the given season* was for this team.

    Anchoring on each player's latest game (not "ever played for the team") keeps a mid-season
    trade on one roster only — the team they were last with — and scopes the roster to the
    season so a full-era backfill doesn't list decades of alumni.
    """
    if season is None:
        return []
    # Rank each player's games in the season by recency; their rank-1 team is their current team.
    ranked = (
        select(
            PlayerGameStats.player_id.label("player_id"),
            PlayerGameStats.team_id.label("team_id"),
            func.row_number()
            .over(
                partition_by=PlayerGameStats.player_id,
                order_by=(Game.game_date.desc(), Game.game_id.desc()),
            )
            .label("rn"),
        )
        .join(Game, Game.game_id == PlayerGameStats.game_id)
        .where(Game.season == season)
        .subquery()
    )
    latest_team_is_this = select(ranked.c.player_id).where(
        ranked.c.rn == 1, ranked.c.team_id == team_id
    )
    return list(
        (
            await session.execute(
                select(Player)
                .where(Player.player_id.in_(latest_team_is_this))
                .order_by(Player.full_name)
            )
        )
        .scalars()
        .all()
    )


async def _season_stats(
    session: AsyncSession, team_id: int, season: str, team_games: list[Game]
) -> TeamSeasonStats:
    """Season-to-date ratings (from the latest team-game feature row) + per-game scoring."""
    ratings = (
        (
            await session.execute(
                select(FeatureTeamGame)
                .where(FeatureTeamGame.team_id == team_id, FeatureTeamGame.season == season)
                .order_by(FeatureTeamGame.game_date.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )

    # Points for/against come straight from the games table (authoritative final scores).
    finals = [g for g in team_games if g.home_score is not None and g.away_score is not None]
    pts = opp_pts = None
    if finals:
        for_pts = [
            g.home_score if g.home_team_id == team_id else g.away_score for g in finals
        ]
        against_pts = [
            g.away_score if g.home_team_id == team_id else g.home_score for g in finals
        ]
        pts = sum(p for p in for_pts if p is not None) / len(finals)
        opp_pts = sum(p for p in against_pts if p is not None) / len(finals)

    # Team rebounds/assists per game: sum within each game, then average across games.
    per_game = (
        select(
            func.sum(PlayerGameStats.reb).label("reb"),
            func.sum(PlayerGameStats.ast).label("ast"),
        )
        .join(Game, Game.game_id == PlayerGameStats.game_id)
        .where(PlayerGameStats.team_id == team_id, Game.season == season)
        .group_by(PlayerGameStats.game_id)
        .subquery()
    )
    reb_ast = (
        await session.execute(select(func.avg(per_game.c.reb), func.avg(per_game.c.ast)))
    ).one()

    return TeamSeasonStats(
        off_rating=_dec(ratings.season_off_rating) if ratings else None,
        def_rating=_dec(ratings.season_def_rating) if ratings else None,
        net_rating=_dec(ratings.season_net_rating) if ratings else None,
        pace=_dec(ratings.season_pace) if ratings else None,
        pts=pts,
        opp_pts=opp_pts,
        reb=_dec(reb_ast[0]),
        ast=_dec(reb_ast[1]),
    )


async def list_teams(
    session: AsyncSession, *, page: int = 1, page_size: int = 50
) -> Page[TeamSummary]:
    """``GET /teams`` — all teams (paginated, alphabetical)."""
    total = (await session.execute(select(func.count()).select_from(Team))).scalar_one()
    query = select(Team).order_by(Team.full_name).offset((page - 1) * page_size).limit(page_size)
    teams = (await session.execute(query)).scalars().all()
    return Page(
        items=[_to_summary(team) for team in teams], total=total, page=page, page_size=page_size
    )


async def get_team(session: AsyncSession, team_id: int) -> TeamSummary | None:
    """``GET /teams/{team_id}`` — one team, or ``None`` if it doesn't exist."""
    team = await session.get(Team, team_id)
    return None if team is None else _to_summary(team)


async def team_profile(
    session: AsyncSession,
    team_id: int,
    *,
    season: str | None = None,
    recent_limit: int = RECENT_GAMES,
) -> TeamProfile | None:
    """``GET /teams/{team_id}/profile`` — record, roster, recent games, and season stats.

    Scoped to ``season`` (defaults to the team's latest season). ``None`` if the team is unknown.
    """
    team = await session.get(Team, team_id)
    if team is None:
        return None

    available = await _available_seasons(session, team_id)
    resolved = season if season in available else (available[0] if available else None)

    team_games: list[Game] = []
    if resolved is not None:
        team_games = list(
            (
                await session.execute(
                    select(Game)
                    .where(
                        ((Game.home_team_id == team_id) | (Game.away_team_id == team_id)),
                        Game.season == resolved,
                    )
                    .order_by(Game.game_date.desc())
                )
            )
            .scalars()
            .all()
        )

    wins = sum(1 for g in team_games if _team_won(g, team_id) is True)
    losses = sum(1 for g in team_games if _team_won(g, team_id) is False)

    roster_players = await _current_roster(session, team_id, season=resolved)
    roster = [
        PlayerSummary(
            player_id=p.player_id,
            full_name=p.full_name,
            position=p.position,
            is_active=p.is_active,
        )
        for p in roster_players
    ]

    stats = (
        await _season_stats(session, team_id, resolved, team_games)
        if resolved is not None and team_games
        else None
    )
    recent = await games_service.summarize_games(session, list(team_games[:recent_limit]))
    return TeamProfile(
        team=_to_summary(team),
        season=resolved,
        available_seasons=available,
        wins=wins,
        losses=losses,
        stats=stats,
        roster=roster,
        recent_games=recent,
    )


async def head_to_head(
    session: AsyncSession, team_id: int, opponent_id: int, *, season: str | None = None
) -> HeadToHead | None:
    """``GET /teams/{team_id}/head-to-head?opponent=`` — the series between two teams.

    Returns ``None`` if either team is unknown. Only played (final-score) games count toward the
    record; the game list is most-recent-first so the frontend can lead with the last meeting.
    ``season`` scopes the series to one season (all seasons when omitted).
    """
    team = await session.get(Team, team_id)
    opponent = await session.get(Team, opponent_id)
    if team is None or opponent is None:
        return None

    conditions = [
        ((Game.home_team_id == team_id) & (Game.away_team_id == opponent_id))
        | ((Game.home_team_id == opponent_id) & (Game.away_team_id == team_id))
    ]
    if season is not None:
        conditions.append(Game.season == season)
    matchups = (
        (
            await session.execute(
                select(Game).where(*conditions).order_by(Game.game_date.desc())
            )
        )
        .scalars()
        .all()
    )

    team_wins = sum(1 for g in matchups if _team_won(g, team_id) is True)
    opponent_wins = sum(1 for g in matchups if _team_won(g, team_id) is False)
    games = await games_service.summarize_games(session, list(matchups))
    return HeadToHead(
        team=_to_summary(team),
        opponent=_to_summary(opponent),
        team_wins=team_wins,
        opponent_wins=opponent_wins,
        games=games,
    )
