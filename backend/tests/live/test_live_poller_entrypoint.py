"""The poller command: replaying a stored game, and refusing to start without a model."""

from collections.abc import Callable
from datetime import date

import pytest
from nbaforecast.api.model_provider import ModelProvider
from nbaforecast.entrypoints import live_poller
from nbaforecast.live.replay import replay_from_database
from nbaforecast.live.schemas import LiveWinProb
from nbaforecast.live.store import LiveStore
from nbaforecast.storage.database import Base
from nbaforecast.storage.models import Game, PlayByPlay, Team
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from tests.live._support import GAME_ID, fitted_model, synthetic_play_by_play


@pytest.fixture
async def session():  # type: ignore[no-untyped-def]
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        tables = [Team.__table__, Game.__table__, PlayByPlay.__table__]
        await conn.run_sync(Base.metadata.create_all, tables=tables)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        for team_id, code in ((1, "HOM"), (2, "AWY")):
            session.add(
                Team(
                    team_id=team_id,
                    abbreviation=code,
                    full_name=f"{code} Team",
                    arena_lat=0.0,
                    arena_lon=0.0,
                )
            )
        session.add(
            Game(
                game_id=GAME_ID,
                season="2025-26",
                season_start_year=2025,
                season_type="Regular Season",
                game_date=date(2025, 10, 21),
                home_team_id=1,
                away_team_id=2,
                status="final",
            )
        )
        await session.flush()
        for row in synthetic_play_by_play(overtime=True).astype(object).to_dict("records"):
            session.add(PlayByPlay(**{str(k): None if v != v else v for k, v in row.items()}))
        await session.commit()
        yield session
    await engine.dispose()


async def test_replay_of_a_stored_game_ends_with_its_result(
    session: AsyncSession, store: LiveStore
) -> None:
    feed = await replay_from_database(session, GAME_ID)
    for _ in range(2):  # a second replay must work too, not be ignored as "backwards"
        await live_poller.replay(feed, store, fitted_model(), interval=0)  # type: ignore[arg-type]
        state = await store.get(GAME_ID)
        assert state is not None
        assert (state.mode, state.status) == ("replay", "final")
        assert state.home_team.full_name == "HOM Team"
        feed = await replay_from_database(session, GAME_ID)


async def test_replay_of_an_unknown_game_says_so(session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="not in the database"):
        await replay_from_database(session, "nope")


async def test_replay_never_replaces_a_game_in_progress(
    session: AsyncSession, store: LiveStore, make_update: Callable[..., LiveWinProb]
) -> None:
    await store.publish(make_update(game_id=GAME_ID))
    feed = await replay_from_database(session, GAME_ID)
    with pytest.raises(SystemExit, match="being played right now"):
        await live_poller.replay(feed, store, fitted_model(), interval=0)  # type: ignore[arg-type]


def test_no_model_stops_the_command_before_any_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ModelProvider, "reload", lambda self, name: False)
    with pytest.raises(SystemExit, match="champion"):
        live_poller._load_model()
