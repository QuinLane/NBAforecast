"""``GET /games/{id}/win-probability`` over a seeded play-by-play table."""

from fastapi.testclient import TestClient
from nbaforecast.api.model_provider import ModelProvider
from nbaforecast.models.win_probability.in_game import LightGBMInGameWinProbHead
from nbaforecast.storage.database import Base
from nbaforecast.storage.models import PlayByPlay
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.live._support import fitted_model, synthetic_play_by_play


async def test_timeline_scores_the_stored_play_by_play(
    client: TestClient,
    seeded_engine: AsyncEngine,
    trained_model_provider: ModelProvider,
    sample_game_id: str,
) -> None:
    pbp = synthetic_play_by_play(sample_game_id).astype(object)
    async with seeded_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all, tables=[PlayByPlay.__table__])
    async with AsyncSession(seeded_engine) as session:
        session.add_all(
            PlayByPlay(**{str(k): None if v != v else v for k, v in row.items()})
            for row in pbp.to_dict("records")
        )
        await session.commit()
    trained_model_provider._heads["in_game_win"] = LightGBMInGameWinProbHead()
    trained_model_provider._models["in_game_win"] = fitted_model().model

    response = client.get(f"/api/v1/games/{sample_game_id}/win-probability")

    assert response.status_code == 200
    points = response.json()["points"]
    assert len(points) == len(pbp.dropna())
    assert points[0]["clock"] == "12:00"
    assert points[-1]["description"] == "End of game"
