"""Live router: today's games and a stream per game, read from Redis only.

The poller (``entrypoints/live_poller.py``) does the fetching and the modelling; nothing here
runs a prediction. See plans/live-system-build.md.
"""

import logging
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from redis.exceptions import RedisError

from nbaforecast.api.deps import get_live_store
from nbaforecast.live.schemas import LiveGames, LiveGameState
from nbaforecast.live.store import LiveStore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/live", tags=["live"])

UNAVAILABLE = "live updates are unavailable"


@router.get("/games", response_model=LiveGames)
async def list_live_games(store: LiveStore = Depends(get_live_store)) -> LiveGames:
    try:
        return LiveGames(games=await store.list_games())
    except RedisError as exc:
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from exc


@router.get(
    "/games/{game_id}/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "LiveGameState events"}},
)
async def stream_live_game(
    game_id: str, store: LiveStore = Depends(get_live_store)
) -> StreamingResponse:
    """Server-Sent Events: the game's latest state, then every change until it is over."""
    try:
        if await store.get(game_id) is None:
            raise HTTPException(status_code=404, detail=f"no live data for game {game_id!r}")
        updates = store.follow(game_id)
        # Subscribing here, not in the response body, lets a full connection pool be a 503.
        first = await anext(updates)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from exc
    return StreamingResponse(
        _events(first, updates),
        media_type="text/event-stream",
        # no-transform: a proxy that compresses would hold events back.
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


async def _events(
    first: LiveGameState | None, updates: AsyncGenerator[LiveGameState | None]
) -> AsyncIterator[str]:
    async with aclosing(updates):
        yield _event(first)
        try:
            async for state in updates:
                yield _event(state)
        except RedisError:
            # The browser reconnects by itself and starts again from the latest state.
            logger.warning("live stream ended: lost Redis", exc_info=True)


def _event(state: LiveGameState | None) -> str:
    if state is None:
        return ": still here\n\n"
    return f"id: {state.version}\ndata: {state.model_dump_json()}\n\n"
