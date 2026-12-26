"""``POST /api/v1/ask`` with a stand-in model and database."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from nbaforecast.api.deps import get_answer_model, get_ask_database
from nbaforecast.api.main import app
from nbaforecast.ask.answer_model import (
    ClarificationResponse,
    ModelResponse,
    QueryResponse,
    RefusalResponse,
)
from nbaforecast.ask.database import QueryResult
from nbaforecast.ask.errors import AskError, AskUnavailableError
from nbaforecast.config.settings import get_settings

QUERY = QueryResponse(
    kind="query",
    sql="SELECT player, ppg FROM games WHERE season_type = 'Regular Season' HAVING COUNT(*) >= 50",
    answer_template="{player} averaged the most points: {ppg}",
    min_games=50,
)


class FakeModel:
    def __init__(self, response: ModelResponse) -> None:
        self.response = response

    async def respond(self, question: str) -> ModelResponse:
        return self.response


class FakeDatabase:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def run(self, sql: str) -> QueryResult:
        if self.error:
            raise self.error
        return QueryResult(["player", "ppg"], [["Ann", 30.5], ["Bo", 29.0]], truncated=False)


@pytest.fixture
def client() -> Iterator[TestClient]:
    # Not used as a context manager, so the lifespan (MLflow model loading) doesn't run.
    yield TestClient(app)
    app.dependency_overrides.clear()


def _ask(
    client: TestClient, response: ModelResponse, error: Exception | None = None
) -> tuple[int, dict[str, object]]:
    app.dependency_overrides[get_answer_model] = lambda: FakeModel(response)
    app.dependency_overrides[get_ask_database] = lambda: FakeDatabase(error)
    reply = client.post("/api/v1/ask", json={"question": "Who averaged the most points?"})
    return reply.status_code, reply.json()


def test_answered(client: TestClient) -> None:
    status, body = _ask(client, QUERY)
    assert status == 200
    assert body == {
        "status": "answered",
        "sentence": (
            "Ann averaged the most points: 30.5 (2025-26 regular season, minimum 50 games)."
        ),
        "columns": ["player", "ppg"],
        "rows": [["Ann", 30.5], ["Bo", 29.0]],
        "truncated": False,
        "sql": QUERY.sql,
        "season": "2025-26",
        "season_type": "Regular Season",
        "reason": None,
        "clarifying_question": None,
        "options": [],
    }


def test_refused(client: TestClient) -> None:
    status, body = _ask(client, RefusalResponse(kind="refusal", reason="No salary data."))
    assert status == 200
    assert body["status"] == "refused"
    assert body["reason"] == "No salary data."
    assert body["sql"] is None


def test_clarify(client: TestClient) -> None:
    options = ["How many points did Jalen Williams average?", "…or Mark Williams?"]
    status, body = _ask(
        client,
        ClarificationResponse(kind="clarification", question="Which Williams?", options=options),
    )
    assert status == 200
    assert body["status"] == "clarify"
    assert body["clarifying_question"] == "Which Williams?"
    assert body["options"] == options


def test_a_failed_query_is_refused_with_its_reason(client: TestClient) -> None:
    status, body = _ask(client, QUERY, AskError("That question took too long to work out."))
    assert status == 200
    assert body["status"] == "refused"
    assert body["reason"] == "That question took too long to work out."


def test_unreachable_database_is_503(client: TestClient) -> None:
    status, body = _ask(client, QUERY, AskUnavailableError("could not connect"))
    assert status == 503
    assert body["detail"] == "could not connect"


def test_missing_login_is_503_and_never_uses_the_main_one(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "ask_postgres_url", None)
    reply = client.post("/api/v1/ask", json={"question": "Who averaged the most points?"})
    assert reply.status_code == 503
    assert "NBAF_ASK_POSTGRES_URL" in reply.json()["detail"]


def test_refusals_work_without_the_login(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "ask_postgres_url", None)
    reply = client.post("/api/v1/ask", json={"question": "Who has the highest salary?"})
    assert reply.status_code == 200
    assert reply.json()["status"] == "refused"


def test_a_mislabelled_season_is_refused(client: TestClient) -> None:
    status, body = _ask(client, QUERY.model_copy(update={"season_type": "Playoffs"}))
    assert status == 200
    assert body["status"] == "refused"


@pytest.mark.parametrize("question", ["", "   ", "x" * 301])
def test_empty_and_very_long_questions_are_422(client: TestClient, question: str) -> None:
    app.dependency_overrides[get_ask_database] = lambda: FakeDatabase()
    assert client.post("/api/v1/ask", json={"question": question}).status_code == 422


def test_the_website_may_post_from_another_port(client: TestClient) -> None:
    reply = client.options(
        "/api/v1/ask",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert reply.status_code == 200
