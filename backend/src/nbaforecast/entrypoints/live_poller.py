"""Entrypoint for the live poller: real games, or a replay of a finished one.

``nbaforecast-poller`` polls today's games until stopped.
``nbaforecast-poller --replay 0022500001`` replays a game stored in Postgres.
``nbaforecast-poller --replay-file tests/fixtures/pbp.json`` replays a saved payload.
"""

import argparse
import asyncio
import logging
import warnings
from pathlib import Path

import httpx

from nbaforecast.api.deps import get_live_store
from nbaforecast.api.model_provider import HEAD_REGISTRY, LoadedHead, ModelProvider
from nbaforecast.config.settings import get_settings
from nbaforecast.live.feed import NbaLiveFeed
from nbaforecast.live.poller import LivePoller
from nbaforecast.live.replay import ReplayFeed, replay_from_database, replay_from_file
from nbaforecast.live.store import LiveStore
from nbaforecast.storage.database import get_sessionmaker

IN_GAME_WIN_HEAD = "in_game_win"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Publish live win probability to Redis.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--replay", metavar="GAME_ID", help="Replay a finished game from Postgres.")
    source.add_argument(
        "--replay-file", type=Path, metavar="PATH", help="Replay a saved PlayByPlayV3 payload."
    )
    parser.add_argument(
        "--interval", type=float, default=1.0, help="Seconds between replayed events (default 1)."
    )
    return parser.parse_args()


def _load_model() -> LoadedHead:
    provider = ModelProvider(heads={IN_GAME_WIN_HEAD: HEAD_REGISTRY[IN_GAME_WIN_HEAD]})
    if not provider.reload(IN_GAME_WIN_HEAD):
        raise SystemExit(
            f"no {IN_GAME_WIN_HEAD} champion could be loaded from MLflow; "
            f"train one with: nbaforecast-train --heads {IN_GAME_WIN_HEAD}"
        )
    return provider.get(IN_GAME_WIN_HEAD)


async def poll(store: LiveStore, model: LoadedHead) -> None:
    """Poll the NBA live feed until cancelled."""
    async with httpx.AsyncClient() as client:
        poller = LivePoller(
            NbaLiveFeed(client), store, model, poll_seconds=get_settings().live_poll_seconds
        )
        await poller.run()


async def replay(feed: ReplayFeed, store: LiveStore, model: LoadedHead, *, interval: float) -> None:
    """Replay one finished game from its first event to its result."""
    current = await store.get(feed.game_id)
    if current is not None and current.mode == "live" and current.status == "live":
        raise SystemExit(f"game {feed.game_id} is being played right now; not replacing it")
    await store.clear(feed.game_id)  # otherwise the last replay's final looks like progress
    await LivePoller(feed, store, model, mode="replay", poll_seconds=interval).run(until_final=True)


async def _run(args: argparse.Namespace) -> None:
    model = _load_model()
    store = get_live_store()
    if args.replay_file:
        feed = replay_from_file(args.replay_file)
    elif args.replay:
        async with get_sessionmaker()() as session:
            feed = await replay_from_database(session, args.replay)
    else:
        await poll(store, model)
        return
    await replay(feed, store, model, interval=args.interval)


def main() -> None:
    """Configure logging and run the poller (blocks)."""
    args = _parse_args()
    logging.basicConfig(level=get_settings().log_level)
    # httpx logs every request at INFO, which would drown the poller's own messages.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # shap repeats this on every prediction, which here means every few seconds.
    warnings.filterwarnings("ignore", message="LightGBM binary classifier with TreeExplainer")
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
