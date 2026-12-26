"""Run a question's query through the read-only ask login.

``scripts/create_ask_role.py`` creates that login. Every query runs in a read-only transaction
with a time limit, and only the first ``MAX_ROWS`` rows are fetched.
"""

import datetime
import logging
import math
from dataclasses import dataclass
from decimal import Decimal

import asyncpg
from sqlalchemy.engine import make_url

from nbaforecast.ask.errors import AskError, AskUnavailableError
from nbaforecast.ask.validation import check_query

logger = logging.getLogger(__name__)

STATEMENT_TIMEOUT_SECONDS = 5
# In case the server never answers. Longer, so the server's own limit normally comes first.
CLIENT_TIMEOUT_SECONDS = 7
CONNECT_TIMEOUT_SECONDS = 5
MAX_ROWS = 100
MAX_RESULT_CHARACTERS = 100_000

Cell = str | int | float | bool | None


@dataclass(slots=True)
class QueryResult:
    """A query's rows. ``truncated`` means there were more than ``MAX_ROWS``."""

    columns: list[str]
    rows: list[list[Cell]]
    truncated: bool


class AskDatabase:
    """The read-only login, given as a SQLAlchemy URL like the app's main one.

    ``None`` means it isn't set up: only questions that need a query then fail.
    """

    def __init__(self, url: str | None) -> None:
        self._url = url

    async def run(self, sql: str) -> QueryResult:
        """Check and run one query.

        Raises:
            AskError: The query was refused, failed or took too long.
            AskUnavailableError: The login isn't set up or the database can't be reached.
        """
        if not self._url:
            raise AskUnavailableError("the ask page isn't set up: NBAF_ASK_POSTGRES_URL is not set")
        check_query(sql)
        dsn = make_url(self._url).set(drivername="postgresql").render_as_string(hide_password=False)
        try:
            connection = await asyncpg.connect(
                dsn, timeout=CONNECT_TIMEOUT_SECONDS, command_timeout=CLIENT_TIMEOUT_SECONDS
            )
        except (OSError, TimeoutError, asyncpg.PostgresError) as exc:
            raise AskUnavailableError("the ask database login could not connect") from exc
        try:
            return await self._fetch(connection, sql)
        except (asyncpg.QueryCanceledError, TimeoutError) as exc:
            raise AskError("That question took too long to work out.") from exc
        except (asyncpg.PostgresError, asyncpg.InterfaceError, ValueError, OverflowError) as exc:
            # The last two are values Python can't hold, such as a date before year 1.
            logger.warning("ask query failed: %s", exc)
            raise AskError("The query written for this question didn't work.") from exc
        finally:
            try:
                await connection.close(timeout=CONNECT_TIMEOUT_SECONDS)
            except (OSError, TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError):
                logger.warning("the ask connection didn't close cleanly", exc_info=True)

    async def _fetch(self, connection: asyncpg.Connection, sql: str) -> QueryResult:
        async with connection.transaction(readonly=True):
            await connection.execute(
                f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT_SECONDS}s'"
            )
            statement = await connection.prepare(sql)
            cursor = await statement.cursor()
            records = await cursor.fetch(MAX_ROWS + 1)
        rows = [[_to_cell(value) for value in record] for record in records[:MAX_ROWS]]
        if sum(len(str(cell)) for row in rows for cell in row) > MAX_RESULT_CHARACTERS:
            raise AskError("The answer to that question is too big to show.")
        return QueryResult(
            columns=[attribute.name for attribute in statement.get_attributes()],
            rows=rows,
            truncated=len(records) > MAX_ROWS,
        )


def _to_cell(value: object) -> Cell:
    """Convert a database value to one JSON can carry. Dates become ``YYYY-MM-DD``.

    Raises ``AskError`` for lists, records and anything else that isn't a single value.
    """
    if isinstance(value, Decimal | float):
        number = float(value)
        return number if math.isfinite(number) else None
    if value is None or isinstance(value, str | int):
        return value
    if isinstance(value, datetime.date | datetime.time | datetime.timedelta):
        return str(value)
    raise AskError("The query written for this question gave a value that can't be shown.")
