"""Work out who passed to whom, and store it in the ``assists`` table.

Play-by-play names the passer only in the text of a made shot, e.g.
``Holmgren 1' Cutting Layup Shot (2 PTS) (Dort 1 AST)``. The name is matched against the
passer's teammates in that game's box score, never against every player in the league.

Rebuild the table from the stored plays (safe to run again)::

    python -m nbaforecast.ingestion.assists
"""

import asyncio
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from nbaforecast.storage.database import get_engine, get_sessionmaker
from nbaforecast.storage.models import Assist, PlayByPlay, Player, PlayerGameStats

# "(Dort 1 AST)": the passer's name, then their assists in the game so far.
_ASSIST = re.compile(r"\(([^()]+) (\d+) AST\)")
_SUFFIX = re.compile(r" (jr|sr|ii|iii|iv|v)$")
_EXAMPLES_SHOWN = 10


@dataclass(frozen=True, slots=True)
class Teammate:
    """A player on the passer's team in one game, with their box score assists."""

    player_id: int
    full_name: str
    assists: int


@dataclass(frozen=True, slots=True)
class AssistedPlay:
    """A made shot whose description credits an assist."""

    game_id: str
    event_num: int
    team_id: int
    scorer_id: int
    description: str


@dataclass(frozen=True, slots=True)
class Mismatch:
    """A player whose assists counted from plays differ from the box score."""

    game_id: str
    player_id: int
    from_plays: int
    box_score: int


@dataclass(frozen=True, slots=True)
class AssistResult:
    """Rows ready to store, plus everything that did not add up."""

    rows: list[dict[str, Any]]
    unresolved: list[AssistedPlay]
    mismatches: list[Mismatch]


def shot_points(description: str) -> int:
    """Return the value of a made field goal: 3 if its text says ``3PT``, otherwise 2."""
    return 3 if re.search(r"\b3PT\b", description) else 2


def resolve_passer(description: str, teammates: Sequence[Teammate], scorer_id: int) -> int | None:
    """Return the passer's player id, or ``None`` if the name is unknown or still ambiguous.

    Args:
        description: Play text ending in an assist credit such as ``(Dort 1 AST)``.
        teammates: The box score players on the scoring team in that game.
        scorer_id: The scorer, who cannot have assisted their own shot.
    """
    credit = _ASSIST.search(description)
    if credit is None:
        return None
    name, running_count = credit[1], int(credit[2])

    # Nobody can be on their 5th assist if the box score gives them fewer than 5.
    others = [t for t in teammates if t.player_id != scorer_id and t.assists >= running_count]
    matches = [t for t in others if _name_matches(name, t.full_name)]
    if not matches:
        matches = [t for t in others if _name_matches(name, t.full_name, ignore_suffix=True)]
    return matches[0].player_id if len(matches) == 1 else None


def _name_matches(name: str, full_name: str, *, ignore_suffix: bool = False) -> bool:
    """Whether a play's short name (``Dort``, ``Jal. Williams``) fits a player's full name."""
    # "Jal. Williams" → first name starts with "Jal", surname "Williams".
    first, separator, surname = name.partition(". ")
    if not separator:
        first, surname = "", name

    first, surname, full = _normalize(first), _normalize(surname), _normalize(full_name)
    if ignore_suffix:
        # Only for a suffix missing on one side: "Payton II" is not "Gary Payton III".
        if _SUFFIX.search(surname) and _SUFFIX.search(full):
            return False
        surname, full = _SUFFIX.sub("", surname), _SUFFIX.sub("", full)
    # The leading space makes surnames match whole words: "Smith" is not "Finney-Smith".
    return full.startswith(first) and f" {full}".endswith(f" {surname}")


def _normalize(name: str) -> str:
    """Lower-case a name and drop accents, dots and apostrophes."""
    decomposed = unicodedata.normalize("NFKD", name)
    without_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[.']", "", without_accents).casefold()


def build_assists(
    plays: Sequence[AssistedPlay],
    players: Mapping[tuple[str, int], Sequence[Teammate]],
) -> AssistResult:
    """Resolve every play's passer and check the totals against the box score.

    Args:
        plays: Made shots with an assist.
        players: Box score players, keyed by ``(game_id, team_id)``.
    """
    rows: list[dict[str, Any]] = []
    unresolved: list[AssistedPlay] = []
    counted: Counter[tuple[str, int]] = Counter()
    for play in plays:
        teammates = players.get((play.game_id, play.team_id), [])
        passer_id = resolve_passer(play.description, teammates, play.scorer_id)
        if passer_id is None:
            unresolved.append(play)
            continue
        counted[play.game_id, passer_id] += 1
        rows.append(
            {
                "game_id": play.game_id,
                "event_num": play.event_num,
                "team_id": play.team_id,
                "passer_id": passer_id,
                "scorer_id": play.scorer_id,
                "points": shot_points(play.description),
            }
        )

    mismatches = [
        Mismatch(game_id, t.player_id, counted[game_id, t.player_id], t.assists)
        for (game_id, _), teammates in players.items()
        for t in teammates
        if counted[game_id, t.player_id] != t.assists
    ]
    return AssistResult(rows, unresolved, mismatches)


async def _load_plays(session: AsyncSession) -> list[AssistedPlay]:
    stmt = select(
        PlayByPlay.game_id,
        PlayByPlay.event_num,
        PlayByPlay.team_id,
        PlayByPlay.player1_id,
        PlayByPlay.description,
    ).where(PlayByPlay.action_type == "Made Shot", PlayByPlay.description.contains(" AST)"))
    return [AssistedPlay(*row) for row in await session.execute(stmt)]


async def _load_players(session: AsyncSession) -> dict[tuple[str, int], list[Teammate]]:
    stmt = select(
        PlayerGameStats.game_id,
        PlayerGameStats.team_id,
        PlayerGameStats.player_id,
        Player.full_name,
        PlayerGameStats.ast,
    ).join(Player, Player.player_id == PlayerGameStats.player_id)
    players: defaultdict[tuple[str, int], list[Teammate]] = defaultdict(list)
    for game_id, team_id, player_id, full_name, assists in await session.execute(stmt):
        players[game_id, team_id].append(Teammate(player_id, full_name, assists))
    return players


async def fill_assists(session: AsyncSession) -> AssistResult:
    """Replace the contents of ``assists`` with what the stored plays say, in one transaction."""
    result = build_assists(await _load_plays(session), await _load_players(session))
    await session.execute(delete(Assist))
    if result.rows:
        await session.execute(insert(Assist), result.rows)
    await session.commit()
    return result


async def _run() -> AssistResult:
    try:
        async with get_sessionmaker()() as session:
            return await fill_assists(session)
    finally:
        await get_engine().dispose()


def main() -> None:
    """Fill the table and print how well the names matched."""
    result = asyncio.run(_run())
    print(f"resolved:   {len(result.rows)}")
    print(f"unresolved: {len(result.unresolved)}")
    print(f"mismatches: {len(result.mismatches)} (player-games that differ from the box score)")
    for problem in [*result.unresolved[:_EXAMPLES_SHOWN], *result.mismatches[:_EXAMPLES_SHOWN]]:
        print(f"  {problem}")


if __name__ == "__main__":
    main()
