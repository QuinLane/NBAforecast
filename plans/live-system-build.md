# Live win odds: build spec

> **Goal:** while a game is on, the browser shows a win probability that moves with the score and
> clock, pushed from the server through Redis. When no game is on, a finished game can be replayed
> through exactly the same path.
> Parent: [live-system.md](live-system.md) (the original plan, milestone M4). Where the two
> disagree, this file wins; §12 lists every change and why.

**Status of each slice is in §3.** Anything marked "not built" is a plan, not a feature.

---

## 1. What existed before this branch

| Piece | Where | State |
|---|---|---|
| Game-state features (margin, time left, period) | `features/game_state.py` | Works. Drops events with no score or clock. |
| In-game win model (LightGBM) | `models/win_probability/in_game.py` | Works. Trained by `entrypoints/train.py`, served as head `in_game_win`. |
| Timeline for a finished game | `api/services/games.py` `game_win_probability` | Works. Scores stored play-by-play on request, with drivers. |
| Timeline chart with playback | `frontend/src/components/win-probability-timeline.tsx` | Works, finished games only. |
| Redis server | `docker-compose.yml`, CI service in `.github/workflows/ci.yml` | Running, nothing used it. |
| Redis client | `api/deps.py` `get_redis_client` | Defined, no caller. |
| `live/` package | `live/__init__.py` | A docstring only. |
| Live router | `api/routers/live.py` | An empty router. |
| Poller command | `pyproject.toml` `nbaforecast-poller` | Pointed at `entrypoints/live_poller.py`, which did not exist. |

### Facts that shape the design

1. **Today's games are not in Postgres.** `ingestion/parse.py` `parse_games` only writes finished
   games. So the live lane cannot look a game up in the database, and `/games/[id]` returns 404
   during the game. Live needs its own page, and the live payload must carry the team names.
2. **The in-game model does not know who is playing.** Its only inputs are margin, time left and
   period. So the number at tip-off is the same for every game. The old plan's "tip-off equals the
   pre-game prediction" is not true of this model and is not claimed here (§13).
3. **Stored and live play-by-play are different formats.** Stored rows come from `PlayByPlayV3`:
   unique `actionId`, and a score only on scoring events. The live file has no `actionId`; it has
   `actionNumber` (identity) and `orderNumber` (position), and a score on every event.
4. **The NBA's live feed refused us.** On 2026-12-24 one plain request to
   `cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json` with an honest
   `User-Agent` returned **HTTP 403**. No further requests were made. The parsers are therefore
   written against the payload examples documented in the installed `nba_api` package
   (`nba_api/live/nba/endpoints/scoreboard.py`, `playbyplay.py`), **not against a payload we
   fetched**. The batch code gets past the same refusal by imitating Chrome
   (`ingestion/clients/impersonate.py`). The live client deliberately does not (§13).

## 2. Shape

```
NBA scoreboard + play-by-play ─┐
                               ├─► LiveFeed ─► LivePoller ─► LiveStore (Redis) ─► API ─► browser
finished game (DB or file) ────┘              model + SHAP    SET + PUBLISH       SSE
```

The API never talks to the feed and never runs the model for live games. It only reads Redis.

## 3. Slices, in build order

Each slice works end to end on its own.

| # | Slice | What you can do after it | Status |
|---|---|---|---|
| 1 | Shared scoring function | The existing timeline still works; live uses the same maths | built |
| 2 | Redis store + `GET /live/games` | Put a state in Redis, read it over HTTP | built |
| 3 | Poller + replay + `nbaforecast-poller --replay` | Replay a finished game into Redis | built |
| 4 | `GET /live/games/{id}/stream` | Watch the replay arrive with `curl -N` | built |
| 5 | NBA feed client + polite schedule | Poll real games, **if the feed accepts us** (§13) | built, never run against the real feed |
| 6 | `/live` and `/live/[id]` pages | Watch it in the browser | built |
| 7 | Benchmark script | Measure delay and viewers | built, results in §10 |
| 8 | History list, so a late viewer sees the whole curve | | **not built** |
| 9 | One Redis subscription per game per API process | More viewers per process | **not built** |
| 10 | ESPN fallback feed | Survive one feed stalling | **not built** |
| 11 | Poller picks up a new champion model without a restart | | **not built** |
| 12 | Kubernetes, scaled up before tip-off | | **not built**, outline in §11 |

## 4. Module interfaces

```python
# models/win_probability/timeline.py: moved out of api/services/games.py so both lanes share it
class WinProbabilityPoint(BaseModel): ...       # unchanged fields; re-exported by api/schemas/games.py
def win_probability_points(model, games, play_by_play, *, last_only=False) -> list[WinProbabilityPoint]

# live/schemas.py
class LiveWinProb(BaseModel): ...               # §5, what is stored and published
class LiveGameState(LiveWinProb): stale: bool   # what the API returns

# live/feed.py
class LiveFeed(Protocol):
    async def games(self) -> list[FeedGame]
    async def play_by_play(self, game_id: str) -> pd.DataFrame   # same columns as stored PBP
class NbaLiveFeed: ...                          # real games
# live/replay.py
class ReplayFeed: ...                           # a finished game, one more event per call

# live/store.py: the only module that knows Redis keys
class LiveStore:
    async def publish(self, update: LiveWinProb) -> None
    async def touch(self, game_id: str) -> bool          # "checked, nothing new"
    async def get(self, game_id: str) -> LiveGameState | None
    async def list_games(self) -> list[LiveGameState]
    def follow(self, game_id: str) -> AsyncIterator[LiveGameState | None]
    async def clear(self, game_id: str) -> None

# live/poller.py
class LivePoller:
    async def run_once(self) -> list[FeedGame]
    async def run(self, *, until_final: bool = False) -> None
def next_delay(games, *, now, poll_seconds) -> float                  # after a good cycle
def failure_delay(error, *, failures, poll_seconds) -> float          # after a failed one
```

`live/` never imports `api/`. The entrypoint loads the model with the API's `ModelProvider` and
hands it to the poller, so the layering rule in [engineering-standards.md §3](engineering-standards.md)
holds.

## 5. Redis: keys, payload, expiry

| Key | Type | Holds | Expires |
|---|---|---|---|
| `nbaf:live:game:{game_id}:latest` | string | latest `LiveWinProb` as JSON | 12 h after the last check |
| `nbaf:live:game:{game_id}:heartbeat` | string | `1` | 45 s (`NBAF_LIVE_STALE_AFTER_SECONDS`) |
| `nbaf:live:games` | sorted set | game ids, scored by last check time | entries older than 12 h are trimmed on write |
| `nbaf:live:game:{game_id}:updates` | pub/sub channel | the same JSON as `latest` | nothing is kept |

`publish` runs `SET latest`, `SET heartbeat`, `ZADD`, `ZREMRANGEBYSCORE` and `PUBLISH` in one
`MULTI`, so nobody can be told about an update that a read would not return.

Why both a value and a channel: pub/sub forgets. A viewer who connects between two updates would
see nothing until the next score. The value answers "what is it now", the channel answers "tell me
when it changes".

### Payload

```json
{
  "game_id": "0022500001",
  "mode": "live",
  "status": "live",
  "status_text": "Q4 2:10",
  "start_time": "2025-10-21T23:30:00Z",
  "home_team": {"team_id": 1610612760, "abbreviation": "OKC", "full_name": "Oklahoma City Thunder"},
  "away_team": {"team_id": 1610612745, "abbreviation": "HOU", "full_name": "Houston Rockets"},
  "point": {
    "event_num": 5120000, "period": 4, "clock": "2:10", "seconds_remaining": 130,
    "home_score": 101, "away_score": 99, "home_win_prob": 0.71,
    "description": "...", "drivers": [{"label": "Score margin", "value": "+2", "contribution": 0.2, "direction": "up"}]
  },
  "seen_at": "2025-10-22T01:58:03.120Z",
  "version": 1761098283123
}
```

(The numbers above only show the shape.)

- `mode` is `live` or `replay`. The page labels replays, so a replay can't be mistaken for a game.
- `status` is `scheduled`, `live`, `final` or `postponed`. `point` is null before the first event.
- `seen_at` is when the poller received the feed data. It is the start of the delay measurement.
- `version` only goes up for a given game: `max(previous + 1, now in ms)`. A plain counter would
  restart at 1 if Redis lost its data, and browsers would then ignore every new update.

### When the poller dies

The heartbeat is renewed on every successful check of a game, **even when nothing changed** (a
timeout is quiet but healthy). If the poller stops, or the feed fails for that game, the heartbeat
expires after 45 s and readers see `stale: true` with the last known numbers. The page shows
"Updates paused". `stale` is worked out by the reader and never stored, because a dead process
cannot write "I am dead". Only a `live` game can be stale.

## 6. Reading: never miss an update

`LiveStore.follow` does this, in this order:

1. `SUBSCRIBE`, then **wait for Redis to confirm it**. redis-py's `subscribe()` returns once the
   command is sent; a `GET` on another connection could still overtake it.
2. `GET latest` and send it.
3. Send each published message whose `version` is higher than the last one sent.

Reading first and subscribing second would lose any update that lands in between. This order can
only produce a duplicate, and the version check removes it.

4. Whenever 10 s pass with no message, read `latest` and the heartbeat again. This notices staleness
   and also recovers updates lost if the Redis connection dropped and re-subscribed. If there is
   nothing new, a comment line is sent so proxies keep the connection open.
5. After a `final` or `postponed` state, end the stream.

**Browser reconnects.** `EventSource` reconnects by itself. The server always starts with the
latest state, so there is nothing to resume and `Last-Event-ID` is not needed. The browser drops
anything with a lower `version`, and closes the connection itself on `final`; otherwise it would
reconnect forever.

**Responses.** Unknown game: 404. Redis down or its connection pool full: 503. The response sets
`Cache-Control: no-cache, no-transform`, so a proxy does not hold events back to compress them.

## 7. Being polite to the feed

- One scoreboard request per cycle covers all games. Play-by-play is requested only for games in
  progress, one after another with 0.5 s between requests.
- `If-None-Match` is sent whenever the server gave an `ETag`; a 304 costs almost nothing.
- The client identifies itself honestly and does not imitate a browser.

| Situation | Wait before the next cycle |
|---|---|
| A game is live | 10 s (`NBAF_LIVE_POLL_SECONDS`, minimum 5) |
| Tip-off in under 15 min, or overdue | 60 s |
| Tip-off later | until 15 min before it, at most 15 min |
| Nothing left today | 15 min |
| Timeout, 5xx, 429, broken payload, Redis down | 20 s, 40 s, 80 s … up to 5 min, or `Retry-After` if longer |
| 401 or 403 | 15 min, and the rest of the cycle is dropped |

A refusal sleeps instead of exiting because compose uses `restart: unless-stopped`; exiting would
turn one refusal into a request every few seconds.

We do **not** skip play-by-play when the scoreboard looks unchanged. The two files update
separately, so the scoreboard can move first and then sit still through a timeout, and the last play
would never be fetched.

## 8. Edge cases

| Case | What happens |
|---|---|
| Overtime | `period > 4`; time left is the time left in that overtime, as in training. Shown as OT1, OT2. |
| End of Q4, tied | The state is "period 4, 0:00, margin 0" until overtime starts. The model's number there is weak; it is shown as is. |
| Final | Probability is set to 1 or 0 from the score, with no drivers: it is a result, not a prediction. A tied "final" is ignored as bad data. |
| Postponed | The scoreboard has no code for it that we have seen. Status text starting `PPD` or `Postponed` is treated as postponed. Unverified against a real payload. |
| Same payload again | Compared without `version` and `seen_at`; if equal, only the heartbeat is renewed. |
| Duplicate event | Keep the last row per `actionNumber`. |
| Events out of order | Sorted by `orderNumber`, which also becomes `event_num`. It is not comparable with stored `event_num`. |
| Clock or status goes backwards | Probably an old cached copy, so it is ignored. If three checks in a row agree, it is a real correction and is published. |
| Score corrected at the same clock | Published at once. |
| One game's file fails | Logged, that game goes stale, the others continue. |
| Poller restarts | It reads `latest` back from Redis, so it does not republish an unchanged state. |
| Redis loses its data | `touch` reports the value is gone and the poller publishes it again. |
| Two pollers | Not prevented. Viewers would get duplicates at worst. Run one. |
| No champion model | The poller exits with a clear message before making any request. |

## 9. Test plan

Rules: no network, no Docker. `fakeredis` stands in for Redis.

| Area | How |
|---|---|
| Parsers, politeness, 304, 403, 429 | `httpx.MockTransport`, payloads in the documented shape |
| Store: expiry, versions, stale | `fakeredis` |
| Subscribe-then-read | Publish from inside the gap between the two and assert it arrives exactly once |
| Poller | A scripted feed: repeats, backwards clock, overtime, postponed, one game failing, restart |
| Whole game | Synthetic overtime game replayed through poller and store; every published point must equal the stored-game timeline's point |
| HTTP | `TestClient`, plus a real uvicorn server for streaming and disconnect |
| Real Redis | Marked `real_redis`. Skipped when none is reachable, but **fails** in CI, so it can't be skipped silently |
| Frontend | Vitest with a fake `EventSource` |

### Try it

Needs the Docker stack, a trained `in_game_win` champion and a game with stored play-by-play:

```bash
docker compose up -d
docker compose run --rm poller nbaforecast-poller --replay 0022500001 --interval 0.5
```

Then open `http://localhost:3000/live`. This exact command has not been run yet (Docker was off
while this was built); the same code was run without Docker.

## 10. What to measure, and how

1. **Feed change to browser.** Two parts that must be reported separately:
   - *Waiting to be noticed*: anywhere from 0 to one poll interval (10 s). Set by politeness.
   - *Our own delay*: from `seen_at` to the browser receiving the event. This is what the code controls.
   The NBA's own delay before its file changes is unknown to us and must not be implied to be zero.
2. **Simultaneous viewers.** `scripts/bench_live.py` opens N streams, publishes updates and reports
   p50/p95/max delay, missed updates and failed connections. Raise N until p95 passes 1 s or
   anything fails.

Known limit to test: **each viewer holds one Redis connection**. redis-py's async pool stops at 100
by default, so `NBAF_REDIS_MAX_CONNECTIONS` (default 1000) raises it. Redis itself allows 10,000 by
default. Slice 9 removes the limit.

```bash
docker compose up -d redis api
cd backend && uv run python ../scripts/bench_live.py --viewers 100 --updates 50
```

**Results** (2026-12-24, one Windows PC, API and Redis 7.4.12 in Docker Desktop, 100 viewers, 50
updates 0.2 s apart): all 5,000 updates received, no failed streams, delay from publish to viewer
**p50 14.9 ms, p95 19.7 ms, max 30.3 ms**. Everything ran on one machine, so this includes no
internet delay, no model time and no browser drawing. The limit was not reached: 100 is the most
viewers tried.

`bench_live.py` cannot be tried against `fakeredis`' TCP server: that server never delivers
published messages to a waiting subscriber (checked with plain redis-py). It needs a real Redis.

## 11. Later slices (outline only, not built)

- **8. History.** `RPUSH` each point to a list with the same expiry; the first stream event includes it.
- **9. Shared subscription.** One Redis subscription per game per API process, handing updates to
  each viewer's queue. A slow viewer keeps only the newest update, which is all it needs.
- **10. ESPN fallback.** A second `LiveFeed`. Check its terms first.
- **11. Model reload.** Call `ModelProvider.reload` between games, not during one.
- **12. Kubernetes.** API as a Deployment behind a Service; Redis with one replica; the poller as a
  one-replica Deployment with `strategy: Recreate`, so two never overlap. Scale the API on open
  streams, not CPU, because idle streams use almost none. Since the schedule is known, raise the
  minimum replica count about 15 minutes before the first tip-off (a CronJob or KEDA's cron scaler)
  and lower it after the last final. Scaling down cuts streams, so allow a drain period; browsers
  reconnect to another pod and get the latest state from Redis. Runs locally on `kind` for free.

## 12. Changes from the old plan

| Old plan | Now | Why |
|---|---|---|
| Tip-off equals the pre-game prediction | Dropped | The model has no pre-game input (§1). |
| LightGBM and a neural network compared | LightGBM only | It is trained and served already. |
| ESPN fallback in the first version | Slice 10 | One source has to work first. |
| Save a live timeline table | Dropped | `GET /games/{id}/win-probability` already rebuilds the curve from stored plays. |
| `LivePublisher` transport abstraction | Dropped | `LiveStore.follow` already knows nothing about HTTP. |
| `live/scheduler.py` | One function, `next_delay` | The scoreboard already says what is live. |
| `GET /games/{id}/live` | Dropped | The stream's first event is the same thing. |
| Live tab on `/games/[id]` | Pages under `/live` | That page 404s until the nightly ingest. |
| One stream per game card | The list polls, one game streams | Browsers allow six HTTP/1.1 connections per host; seven cards would freeze the site. |

## 13. Decisions for Quin

1. **Where live data comes from.** The feed refuses an honest client. Options: imitate Chrome as the
   batch code does (works around a refusal, so check the NBA's terms), use a licensed feed, or keep
   live as replay only. **For now (2026-12-24): replay only.** Real polling stays in the code but is
   not run; it only starts if someone runs the `live` Docker profile or the bare command.
2. **Pre-game strength.** Adding the pre-game probability as a model input would make tip-off
   meaningful. That means retraining and a leakage check.
