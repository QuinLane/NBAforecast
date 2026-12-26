"""Check that a query is one plain SELECT over the ask tables before it runs.

This is the second layer. The database login, which can only read these tables, is the first.
"""

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from nbaforecast.ask.answer_model import QueryResponse
from nbaforecast.ask.errors import AskError
from nbaforecast.ask.tables import ASK_TABLES
from nbaforecast.storage.models import Base

# Every function a query may use. None of them can build a huge value.
ALLOWED_FUNCTIONS = (
    # sqlglot counts these as functions too.
    *(exp.And, exp.Or, exp.Case, exp.If, exp.Exists, exp.Cast),
    *(exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max),
    *(exp.Round, exp.Floor, exp.Ceil, exp.Abs),
    *(exp.Coalesce, exp.Nullif, exp.Greatest, exp.Least),
    *(exp.Rank, exp.DenseRank, exp.RowNumber, exp.Lag, exp.Lead, exp.FirstValue, exp.LastValue),
    *(exp.Extract, exp.TimestampTrunc, exp.CurrentDate),
    *(exp.Lower, exp.Upper),
)
_Type = exp.DataType.Type
# Not char(n), which pads, or the reg* types, which look up database objects.
ALLOWED_CASTS = {
    *(_Type.SMALLINT, _Type.INT, _Type.BIGINT, _Type.DECIMAL, _Type.FLOAT, _Type.DOUBLE),
    *(_Type.TEXT, _Type.VARCHAR, _Type.BOOLEAN),
    *(_Type.DATE, _Type.TIMESTAMP, _Type.TIMESTAMPTZ, _Type.INTERVAL),
}

# Writing, SELECT INTO, row locks, and joining text, which can double a value again and again.
FORBIDDEN = (exp.DML, exp.DDL, exp.Command, exp.Into, exp.Lock, exp.DPipe)

# Postgres reads these bare words as functions, but sqlglot reads them as columns.
LOGIN_WORDS = {"user", "current_role", "current_user", "session_user"}

REAL_TABLES = {*Base.metadata.tables, "alembic_version"}


class UnsafeQueryError(AskError):
    """The query isn't a plain SELECT over the ask tables."""


def check_query(sql: str) -> None:
    """Raise ``UnsafeQueryError`` unless ``sql`` is exactly one allowed SELECT."""
    query = _parse(sql)
    if query.find(*FORBIDDEN):
        raise UnsafeQueryError("Only queries that read data can be run.")
    if any(with_.recursive for with_ in query.find_all(exp.With)):
        raise UnsafeQueryError("Recursive queries can't be run.")
    _check_functions(query)
    _check_tables(query)
    _check_shots_event_num(query)


def check_labels(response: QueryResponse) -> None:
    """Raise ``AskError`` unless the query applies the season type and games minimum it states."""
    query = _parse(response.sql)
    stated = set(response.season_type.split(" and "))
    mentioned = {
        literal.name
        for literal in query.find_all(exp.Literal)
        if literal.is_string and literal.name in ("Regular Season", "Playoffs")
    }
    filtered = _season_type_filters(query)
    no_filter_needed = len(stated) == 2 and not mentioned and not filtered
    minimums = {ge.expression.name for ge in query.find_all(exp.GTE) if ge.expression.is_number}

    seasons_match = no_filter_needed or stated == filtered == mentioned
    minimum_matches = response.min_games is None or str(response.min_games) in minimums
    if not seasons_match or not minimum_matches:
        raise AskError("The query for this question doesn't match which games it says it covers.")


def _parse(sql: str) -> exp.Expression:
    try:
        parsed = sqlglot.parse(sql, read="postgres")
    except SqlglotError as exc:
        raise UnsafeQueryError("The query written for this question isn't valid SQL.") from exc

    # A comment after the final semicolon parses as an empty statement.
    statements = [s for s in parsed if s is not None and not isinstance(s, exp.Semicolon)]
    if len(statements) != 1 or not isinstance(statements[0], exp.Select | exp.SetOperation):
        raise UnsafeQueryError("Only a single SELECT query can be run.")
    return statements[0]


def _season_type_filters(query: exp.Expression) -> set[str]:
    """The values ``season_type`` is compared with. A negated comparison doesn't count."""
    values: set[str] = set()
    for column in query.find_all(exp.Column):
        condition = column.parent
        if column.name != "season_type" or column.find_ancestor(exp.Not):
            continue
        if isinstance(condition, exp.EQ):
            compared = [condition.this, condition.expression]
        elif isinstance(condition, exp.In):
            compared = condition.expressions
        else:
            continue
        values |= {value.name for value in compared if isinstance(value, exp.Literal)}
    return values


def _check_functions(query: exp.Expression) -> None:
    for function in query.find_all(exp.Func):
        if not isinstance(function, ALLOWED_FUNCTIONS):
            name = function.name if isinstance(function, exp.Anonymous) else function.sql_name()
            raise UnsafeQueryError(f"The query uses a function that isn't allowed: {name}")
    for cast in query.find_all(exp.Cast):
        if not isinstance(cast.to, exp.DataType) or cast.to.this not in ALLOWED_CASTS:
            raise UnsafeQueryError(f"The query uses a type that isn't allowed: {cast.to.sql()}")
    for column in query.find_all(exp.Column):
        if not column.table and column.name.lower() in LOGIN_WORDS:
            raise UnsafeQueryError(f"The query uses a function that isn't allowed: {column.name}")


def _check_tables(query: exp.Expression) -> None:
    cte_names = {cte.alias.lower() for cte in query.find_all(exp.CTE)}
    for name in cte_names:
        if name in REAL_TABLES or name.startswith("pg_"):
            raise UnsafeQueryError(f"The query reuses the name of a real table: {name}")
    for table in query.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            continue  # a function in FROM, covered by the function check
        name = table.name.lower()
        is_cte = name in cte_names and not table.db
        in_public = not table.catalog and table.db.lower() in ("", "public")
        if not is_cte and not (in_public and name in ASK_TABLES):
            raise UnsafeQueryError(f"The query reads a table that isn't allowed: {table.name}")


def _check_shots_event_num(query: exp.Expression) -> None:
    """Refuse ``shots.event_num``: its numbering differs from the other tables' ``event_num``.

    The login can't read the column either. This gives a clear reason for the usual ways to use it.
    """
    refused = UnsafeQueryError(
        "The query uses event_num from shots, which doesn't match event_num in other tables."
    )
    for select in query.find_all(exp.Select):
        sources = _sources(select)
        if "shots" not in sources.values():
            continue
        for item in select.expressions:
            is_table_star = isinstance(item, exp.Column) and isinstance(item.this, exp.Star)
            if isinstance(item, exp.Star) or (is_table_star and sources.get(item.table) == "shots"):
                raise refused
        for join in select.args.get("joins") or []:
            shared = {column.name for column in join.args.get("using") or []}
            if "event_num" in shared or join.method == "NATURAL":
                raise refused
    for column in query.find_all(exp.Column):
        if column.name.lower() == "event_num" and _table_of(column) == "shots":
            raise refused


def _sources(select: exp.Select) -> dict[str, str]:
    """The tables a SELECT reads directly: the name it uses for each → the table's own name."""
    clauses = [select.args.get("from_"), *(select.args.get("joins") or [])]
    tables = [clause.this for clause in clauses if clause and isinstance(clause.this, exp.Table)]
    return {table.alias_or_name.lower(): table.name.lower() for table in tables}


def _table_of(column: exp.Column) -> str | None:
    """The table a column comes from. Without a prefix, ``shots`` if the SELECT reads it."""
    select = column.find_ancestor(exp.Select)
    while select:
        sources = _sources(select)
        if not column.table:
            return "shots" if "shots" in sources.values() else None
        if column.table.lower() in sources:
            return sources[column.table.lower()]
        select = select.find_ancestor(exp.Select)
    return None
