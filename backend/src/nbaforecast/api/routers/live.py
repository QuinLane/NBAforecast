"""Live router: today's games and a stream per game, read from Redis only.

The poller (``entrypoints/live_poller.py``) does the fetching and the modelling; nothing here
runs a prediction. See plans/live-system-build.md.
"""

from fastapi import APIRouter, Depends, HTTPException
from redis.exceptions import RedisError

from nbaforecast.api.deps import get_live_store
from nbaforecast.live.schemas import LiveGames
from nbaforecast.live.store import LiveStore

router = APIRouter(prefix="/live", tags=["live"])


@router.get("/games", response_model=LiveGames)
async def list_live_games(store: LiveStore = Depends(get_live_store)) -> LiveGames:
    try:
        return LiveGames(games=await store.list_games())
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="live updates are unavailable") from exc
