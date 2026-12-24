"""Measure the live stream: delay from publish to viewer, and how many viewers fit.

Needs a running API and the same Redis it uses. From backend/:

    uv run python ../scripts/bench_live.py --viewers 100 --updates 50

Publishes a made-up game to Redis, opens one stream per viewer and times each update with one
clock, on one machine. It does not include the wait until the poller notices a change (up to the
poll interval) or the browser drawing it. Raise --viewers until p95 passes a second or streams fail.
"""

import argparse
import asyncio
import statistics
import time
from collections import Counter
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import redis.asyncio as redis
from nbaforecast.config.settings import get_settings
from nbaforecast.live.schemas import LiveGameState, LiveTeam, LiveWinProb
from nbaforecast.live.store import LiveStore
from nbaforecast.models.win_probability.timeline import WinProbabilityPoint


def _update(game_id: str, number: int, *, final: bool = False) -> LiveWinProb:
    return LiveWinProb(
        game_id=game_id,
        mode="replay",
        status="final" if final else "live",
        status_text="benchmark",
        start_time=None,
        home_team=LiveTeam(team_id=1, abbreviation="AAA", full_name="Benchmark A"),
        away_team=LiveTeam(team_id=2, abbreviation="BBB", full_name="Benchmark B"),
        point=WinProbabilityPoint(
            event_num=number,
            period=1,
            clock="1:00",
            seconds_remaining=2220,
            home_score=number,
            away_score=0,
            home_win_prob=0.5,
            description="benchmark",
            drivers=[],
        ),
        seen_at=datetime.now(UTC),
    )


async def _watch(
    client: httpx.AsyncClient, url: str, ready: asyncio.Semaphore, delays: list[float]
) -> str:
    """Follow the game to its end, recording a delay per update. Returns how it ended."""
    try:
        async with client.stream("GET", url) as response:
            if response.status_code != 200:
                return f"HTTP {response.status_code}"
            first = True
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                received = time.time()
                state = LiveGameState.model_validate_json(line.removeprefix("data: "))
                if first:  # the state from before we connected
                    first = False
                    ready.release()
                    continue
                delays.append(received - state.seen_at.timestamp())
                if state.status == "final":
                    return "ok"
        return "ended early"
    except httpx.HTTPError as exc:
        return type(exc).__name__
    finally:
        ready.release()


async def _run(args: argparse.Namespace) -> None:
    game_id = f"bench-{uuid4()}"
    client = redis.from_url(get_settings().redis_url, decode_responses=True)
    store = LiveStore(client)
    delays: list[float] = []
    ready = asyncio.Semaphore(0)
    await store.publish(_update(game_id, 0))
    try:
        limits = httpx.Limits(max_connections=None)
        async with httpx.AsyncClient(limits=limits, timeout=30) as http:
            url = f"{args.api}/api/v1/live/games/{game_id}/stream"
            viewers = [
                asyncio.create_task(_watch(http, url, ready, delays)) for _ in range(args.viewers)
            ]
            for _ in viewers:
                await ready.acquire()
            for number in range(1, args.updates + 1):
                await store.publish(_update(game_id, number, final=number == args.updates))
                await asyncio.sleep(args.gap)
            endings = Counter(await asyncio.gather(*viewers))
    finally:
        await store.clear(game_id)
        info = await client.info("server")
        await client.aclose()

    print(f"redis {info.get('redis_version', 'unknown')}, {args.viewers} viewers")
    print(f"streams: {dict(endings)}")
    print(f"updates received: {len(delays)} of {args.viewers * args.updates}")
    if len(delays) > 1:
        cuts = statistics.quantiles(delays, n=100)
        print(
            f"delay ms: p50 {cuts[49] * 1000:.1f}  p95 {cuts[94] * 1000:.1f}  "
            f"max {max(delays) * 1000:.1f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--viewers", type=int, default=100)
    parser.add_argument("--updates", type=int, default=50)
    parser.add_argument("--gap", type=float, default=0.2, help="Seconds between updates.")
    asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    main()
