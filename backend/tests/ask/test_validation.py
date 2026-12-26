"""Only one plain SELECT over the ask tables gets past validation."""

import pytest
from nbaforecast.ask.answer_model import QueryResponse, SeasonType
from nbaforecast.ask.errors import AskError
from nbaforecast.ask.validation import UnsafeQueryError, check_labels, check_query


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT full_name FROM players",
        "SELECT full_name FROM public.players;",
        "SELECT full_name FROM players; -- done",
        "WITH best AS (SELECT MAX(pts) AS pts FROM player_game_stats) SELECT pts FROM best",
        "SELECT team_id FROM teams UNION SELECT team_id FROM shots",
        "SELECT full_name FROM players WHERE full_name = 'a; DROP TABLE players'",
        "SELECT ROUND(AVG(pts), 1), COUNT(*) FILTER (WHERE is_home) FROM player_game_stats",
        "SELECT RANK() OVER (ORDER BY pts DESC) FROM player_game_stats",
        "SELECT date_trunc('month', game_date), extract(month FROM game_date) FROM games",
        "SELECT lower(full_name), nullif(1, 2), pts::numeric FROM players, player_game_stats",
        "SELECT s.made FROM shots s JOIN games g ON g.game_id = s.game_id",
        "WITH s AS (SELECT made FROM shots s) SELECT s.event_num FROM play_by_play s",
    ],
)
def test_allows_plain_selects(sql: str) -> None:
    check_query(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "not sql at all (",
        "SELECT 1; SELECT 2",
        "SELECT 1; DROP TABLE players",
        "INSERT INTO players (player_id) VALUES (1)",
        "UPDATE players SET full_name = 'x'",
        "DELETE FROM players",
        "DROP TABLE players",
        "CREATE TABLE copy AS SELECT * FROM players",
        "COPY players TO PROGRAM 'cat'",
        "SET statement_timeout = 0",
        "EXPLAIN ANALYZE SELECT 1",
        "DO $$ BEGIN END $$",
        "CALL anything()",
        # Writes, copies and locks inside a SELECT.
        "WITH gone AS (DELETE FROM players RETURNING *) SELECT * FROM gone",
        "WITH new AS (INSERT INTO teams (team_id) VALUES (1) RETURNING *) SELECT * FROM new",
        "WITH new AS (UPDATE teams SET city = 'x' RETURNING *) SELECT * FROM new",
        "SELECT * INTO copy FROM players",
        "SELECT * FROM players FOR UPDATE",
        "SELECT * FROM players FOR SHARE",
        # Functions that wait, change settings, read files or run other SQL.
        "SELECT pg_sleep(60)",
        "SELECT pg_catalog.pg_sleep(60)",
        'SELECT "pg_sleep"(60)',
        "SELECT * FROM pg_sleep(60)",
        "SELECT * FROM ROWS FROM (pg_sleep(60))",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT query_to_xml('SELECT 1', true, true, '')",
        "SELECT repeat('x', 1000000000)",
        # Functions and types that can build huge values.
        "SELECT string_agg(description, ',') FROM play_by_play, generate_series(1, 1000)",
        "SELECT format('%1000000000s', 'x')",
        "WITH RECURSIVE t AS (SELECT 'x' AS s UNION ALL SELECT s || s FROM t) SELECT * FROM t",
        "WITH a AS (SELECT 'x' || 'x' AS s), b AS (SELECT s || s AS s FROM a) SELECT s FROM b",
        "SELECT array_agg(a.full_name) FROM players a, players b",
        "SELECT ARRAY[1, 2]",
        "SELECT json_agg(full_name) FROM players",
        "SELECT n FROM generate_series(1, 10) AS n",
        "SELECT replace(full_name, 'a', 'aaaa') FROM players",
        "SELECT regexp_replace(full_name, 'a', 'aaaa', 'g') FROM players",
        "SELECT 'x'::char(10000000)",
        "SELECT 10::numeric ^ 100000",
        # Facts about the server and the login.
        "SELECT version()",
        "SELECT current_user",
        "SELECT user",
        "SELECT 'players'::regclass",
        # Tables outside the list.
        "SELECT * FROM pg_roles",
        "SELECT * FROM pg_catalog.pg_roles",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM predictions",
        "SELECT * FROM players WHERE player_id IN (SELECT game_id FROM ingested_games)",
        "SELECT * FROM (WITH pg_roles AS (SELECT 1) SELECT * FROM pg_roles) a, pg_roles",
        "SELECT * FROM other.players",
        "WITH secret AS (SELECT 1) SELECT * FROM public.secret",
        "WITH players AS (SELECT 1 AS n) SELECT n FROM players",
        "WITH predictions AS (SELECT 1 AS n) SELECT n FROM predictions",
    ],
)
def test_refuses_everything_else(sql: str) -> None:
    with pytest.raises(UnsafeQueryError):
        check_query(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT event_num FROM shots",
        "SELECT 1 FROM shots s JOIN play_by_play b ON b.event_num = s.event_num",
        "SELECT 1 FROM shots JOIN assists USING (game_id, event_num)",
        "SELECT 1 FROM shots NATURAL JOIN assists",
        "SELECT * FROM shots",
        "SELECT s.* FROM shots AS s",
    ],
)
def test_refuses_the_event_num_of_shots(sql: str) -> None:
    with pytest.raises(UnsafeQueryError, match="event_num"):
        check_query(sql)


REGULAR = "SELECT COUNT(*) FROM games WHERE season_type = 'Regular Season'"
PLAYOFFS = "SELECT COUNT(*) FROM games WHERE season_type = 'Playoffs'"
BOTH = "SELECT COUNT(*) FROM games WHERE season_type IN ('Regular Season', 'Playoffs')"
NEITHER = "SELECT COUNT(*) FROM games"
MINIMUM = REGULAR + " HAVING COUNT(*) >= 50"


def _response(
    sql: str, season_type: SeasonType = "Regular Season", min_games: int | None = None
) -> QueryResponse:
    return QueryResponse(
        kind="query", sql=sql, answer_template="", season_type=season_type, min_games=min_games
    )


@pytest.mark.parametrize(
    "response",
    [
        _response(REGULAR),
        _response(PLAYOFFS, "Playoffs"),
        _response(BOTH, "Regular Season and Playoffs"),
        _response(NEITHER, "Regular Season and Playoffs"),
        _response(MINIMUM, min_games=50),
    ],
)
def test_allows_labels_that_match_the_query(response: QueryResponse) -> None:
    check_labels(response)


@pytest.mark.parametrize(
    "response",
    [
        _response(PLAYOFFS),
        _response(REGULAR, "Playoffs"),
        _response(BOTH),
        _response(NEITHER),
        _response(REGULAR, "Regular Season and Playoffs"),
        _response(REGULAR.replace("=", "<>")),
        _response("SELECT COUNT(*) FROM games WHERE NOT season_type = 'Regular Season'"),
        _response("SELECT 'Regular Season' FROM games"),
        _response(REGULAR, min_games=50),
        _response(REGULAR + " LIMIT 50", min_games=50),
        _response(MINIMUM, min_games=5),
    ],
)
def test_refuses_labels_that_do_not_match_the_query(response: QueryResponse) -> None:
    with pytest.raises(AskError, match="which games"):
        check_labels(response)
