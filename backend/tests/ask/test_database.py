"""The ask login itself, against a real Postgres (skipped when it isn't set up).

These go around ``check_query`` on purpose, to prove the database refuses on its own. Nothing here
can change data even if a check fails: every statement runs in a transaction that is rolled back.
"""

import asyncio
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest
import pytest_asyncio
from nbaforecast.ask import database
from nbaforecast.ask.database import MAX_ROWS, AskDatabase
from nbaforecast.ask.errors import AskError, AskUnavailableError
from nbaforecast.ask.tables import ASK_TABLES
from nbaforecast.config.settings import get_settings
from sqlalchemy.engine import make_url


def _dsn() -> str:
    url = get_settings().ask_postgres_url or "postgresql://"
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


async def _can_connect() -> bool:
    if not get_settings().ask_postgres_url:
        return False
    try:
        connection = await asyncpg.connect(_dsn(), timeout=3)
    except (OSError, TimeoutError, asyncpg.PostgresError):
        return False
    await connection.close()
    return True


needs_login = pytest.mark.skipif(
    not asyncio.run(_can_connect()), reason="ask database login not set up"
)


@pytest_asyncio.fixture
async def raw_connection() -> AsyncIterator[asyncpg.Connection]:
    """The ask login in a read-write transaction, so only its permissions are in the way."""
    connection = await asyncpg.connect(_dsn())
    transaction = connection.transaction()
    await connection.execute("SET default_transaction_read_only = off")
    await transaction.start()
    yield connection
    await transaction.rollback()
    await connection.close()


@needs_login
@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO teams (team_id, abbreviation, full_name) VALUES (-1, 'X', 'X')",
        "UPDATE teams SET city = city WHERE false",
        "DELETE FROM teams WHERE false",
        "UPDATE assists SET points = points WHERE false",
        "DELETE FROM assists WHERE false",
        "WITH gone AS (DELETE FROM teams WHERE false RETURNING *) SELECT * FROM gone",
        "SELECT * FROM teams WHERE false FOR UPDATE",
        "SELECT * INTO ask_copy FROM teams WHERE false",
        "CREATE TABLE ask_copy (id int)",
        "SELECT * FROM predictions",
        "SELECT event_num FROM shots",
        "SELECT * FROM shots",
        "SELECT * FROM alembic_version",
        "SELECT * FROM pg_authid",
        "SELECT pg_read_file('/etc/passwd')",
    ],
)
async def test_the_login_has_no_other_permissions(
    raw_connection: asyncpg.Connection, sql: str
) -> None:
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await raw_connection.execute(sql)


@needs_login
@pytest.mark.parametrize("table", sorted(ASK_TABLES))
async def test_the_login_can_read_every_ask_table(
    raw_connection: asyncpg.Connection, table: str
) -> None:
    assert await raw_connection.fetchval("SELECT has_any_column_privilege($1, 'SELECT')", table)


@needs_login
async def test_queries_run_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("nbaforecast.ask.database.check_query", lambda sql: None)
    result = await AskDatabase(_dsn()).run("SELECT current_setting('transaction_read_only')")
    assert result.rows == [["on"]]


@needs_login
async def test_slow_queries_are_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(database, "STATEMENT_TIMEOUT_SECONDS", 1)
    monkeypatch.setattr("nbaforecast.ask.database.check_query", lambda sql: None)
    with pytest.raises(AskError, match="too long"):
        await AskDatabase(_dsn()).run("SELECT 1 FROM pg_sleep(10)")


@needs_login
async def test_rows_are_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    # Made-up rows, because the tables are empty in CI.
    monkeypatch.setattr("nbaforecast.ask.database.check_query", lambda sql: None)
    result = await AskDatabase(_dsn()).run("SELECT n FROM generate_series(1, 1000) AS n")
    assert result.columns == ["n"]
    assert len(result.rows) == MAX_ROWS
    assert result.truncated


@needs_login
async def test_a_query_postgres_rejects_becomes_an_ask_error() -> None:
    with pytest.raises(AskError, match="didn't work"):
        await AskDatabase(_dsn()).run("SELECT no_such_column FROM players")


@needs_login
async def test_the_login_can_only_use_a_little_temporary_disk(
    raw_connection: asyncpg.Connection,
) -> None:
    assert await raw_connection.fetchval("SHOW temp_file_limit") == "100MB"


@needs_login
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT make_date(-1, 1, 1)",
        "SELECT '24:00:00'::time",
        "SELECT '5000000-01-01'::date",
        "SELECT array_agg(n) FROM generate_series(1, 3) AS n",
        "SELECT ROW(1, 2)",
        "SELECT repeat('x', 200000)",
    ],
)
async def test_unusable_values_are_refused(monkeypatch: pytest.MonkeyPatch, sql: str) -> None:
    monkeypatch.setattr("nbaforecast.ask.database.check_query", lambda sql: None)
    with pytest.raises(AskError):
        await AskDatabase(_dsn()).run(sql)


@needs_login
async def test_the_client_stops_waiting_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(database, "CLIENT_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr("nbaforecast.ask.database.check_query", lambda sql: None)
    with pytest.raises(AskError, match="too long"):
        await AskDatabase(_dsn()).run("SELECT 1 FROM pg_sleep(3)")


async def test_a_slow_close_does_not_hide_the_real_error(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = MagicMock()
    connection.transaction.side_effect = asyncpg.UndefinedColumnError("no such column")
    connection.close = AsyncMock(side_effect=TimeoutError)
    monkeypatch.setattr(asyncpg, "connect", AsyncMock(return_value=connection))
    with pytest.raises(AskError, match="didn't work"):
        await AskDatabase("postgresql://ask:x@localhost/none").run("SELECT 1")


async def test_unreachable_database_is_reported() -> None:
    # Port 1 is never a Postgres server.
    with pytest.raises(AskUnavailableError):
        await AskDatabase("postgresql+asyncpg://nobody:x@127.0.0.1:1/none").run("SELECT 1")
