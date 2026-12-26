"""The question set that scores how well the AI turns questions into SQL.

Most tests here only check ``questions.json`` itself. The last two run every reference query, as the
main login and then the way the ask page does, and compare the rows with the stored answer. They
need the real 2025-26 data, so they skip when Postgres is not reachable or is empty (as in CI).
"""

import datetime
import json
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from nbaforecast.ask.database import AskDatabase
from nbaforecast.ask.saved_responses import load_saved_responses, normalize_question
from nbaforecast.ask.validation import check_query
from nbaforecast.config.settings import get_settings
from pydantic import ValidationError
from sqlalchemy.engine import make_url

QUESTIONS: list[dict[str, Any]] = json.loads(
    Path(__file__).with_name("questions.json").read_text(encoding="utf-8")
)
ANSWERED = [q for q in QUESTIONS if q["outcome"] == "answered"]
FIELDS = {"id", "topic", "question", "outcome", "sql", "expected", "notes"}

# The expected answers match exactly these loaded games.
LOADED_GAMES = {"Regular Season": 1225, "Playoffs": 85}


def test_there_are_50_questions() -> None:
    assert len(QUESTIONS) == 50


def test_no_saved_sample_is_a_test_question() -> None:
    # Samples will be shown to the AI as examples, which must not give away test answers.
    samples = {normalize_question(saved.question) for saved in load_saved_responses()}
    assert not samples & {normalize_question(q["question"]) for q in QUESTIONS}


def test_ids_and_questions_are_unique() -> None:
    assert len({q["id"] for q in QUESTIONS}) == len(QUESTIONS)
    assert len({q["question"].casefold() for q in QUESTIONS}) == len(QUESTIONS)


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda q: q["id"])
def test_question_shape(question: dict[str, Any]) -> None:
    assert set(question) == FIELDS
    assert all(question[field] for field in ("id", "topic", "question", "notes"))
    assert question["outcome"] in {"answered", "refused", "clarify"}
    if question["outcome"] == "answered":
        assert question["sql"].startswith(("SELECT ", "WITH "))
        assert question["expected"]
    else:
        assert question["sql"] is None
        assert question["expected"] is None


@pytest.mark.parametrize("question", ANSWERED, ids=lambda q: q["id"])
def test_reference_query_passes_the_checker(question: dict[str, Any]) -> None:
    check_query(question["sql"])


@pytest.fixture(scope="module")
def season_db() -> Iterator[psycopg.Connection]:
    """A read-only connection to the loaded 2025-26 season; skips when it isn't there."""
    try:
        url = make_url(get_settings().postgres_url).set(drivername="postgresql")
    except ValidationError:
        pytest.skip("NBAF_POSTGRES_URL is not set")
    try:
        conn = psycopg.connect(
            url.render_as_string(hide_password=False),
            connect_timeout=3,
            options="-c default_transaction_read_only=on -c statement_timeout=30s",
        )
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable")
    with conn:
        if conn.execute("SELECT to_regclass('games')").fetchone() == (None,):
            pytest.skip("the 2025-26 season is not loaded")
        loaded: dict[str, int] = dict(
            conn.execute(
                "SELECT season_type, COUNT(*) FROM games WHERE season = '2025-26' GROUP BY 1"
            ).fetchall()
        )
        if not loaded:
            pytest.skip("the 2025-26 season is not loaded")
        assert loaded == LOADED_GAMES, "games were added or removed: recheck the expected answers"
        yield conn


def _as_json(value: object) -> object:
    """A database value the way ``questions.json`` stores it."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime.date):
        return value.isoformat()
    return value


@pytest.mark.parametrize("question", ANSWERED, ids=lambda q: q["id"])
def test_reference_query_gives_expected_rows(
    question: dict[str, Any], season_db: psycopg.Connection
) -> None:
    cursor = season_db.execute(question["sql"])
    columns = [column.name for column in cursor.description or []]
    rows = [dict(zip(columns, map(_as_json, row), strict=True)) for row in cursor.fetchall()]
    assert rows == question["expected"]


@pytest.mark.usefixtures("season_db")
@pytest.mark.parametrize("question", ANSWERED, ids=lambda q: q["id"])
async def test_reference_query_works_through_the_ask_login(question: dict[str, Any]) -> None:
    url = get_settings().ask_postgres_url
    if not url:
        pytest.skip("NBAF_ASK_POSTGRES_URL is not set")
    result = await AskDatabase(url).run(question["sql"])
    rows = [dict(zip(result.columns, row, strict=True)) for row in result.rows]
    assert rows == question["expected"]
