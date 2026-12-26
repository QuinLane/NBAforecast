"""The answer sentence takes its facts from the query's rows."""

import pytest
from nbaforecast.ask.answer_model import QueryResponse
from nbaforecast.ask.database import Cell, QueryResult
from nbaforecast.ask.errors import AskError
from nbaforecast.ask.sentence import write_sentence

QUESTION = "Who averaged the most points?"


def _response(
    template: str, min_games: int | None = None, ranked_by: str | None = None
) -> QueryResponse:
    return QueryResponse(
        kind="query",
        sql="SELECT 1",
        answer_template=template,
        min_games=min_games,
        ranked_by=ranked_by,
    )


def _result(*rows: list[Cell]) -> QueryResult:
    return QueryResult(columns=["player", "ppg"], rows=list(rows), truncated=False)


def test_fills_the_first_row_and_states_the_scope() -> None:
    sentence = write_sentence(
        QUESTION, _response("{player} averaged {ppg}.", 50), _result(["Ann", 30.5], ["Bo", 20.0])
    )
    assert sentence == "Ann averaged 30.5 (2025-26 regular season, minimum 50 games)."


def test_leaves_out_the_games_minimum_when_there_is_none() -> None:
    sentence = write_sentence(QUESTION, _response("{player} led"), _result(["Ann", 30.5]))
    assert sentence == "Ann led (2025-26 regular season)."


def test_no_rows() -> None:
    sentence = write_sentence(QUESTION, _response("{player} led"), _result())
    assert sentence == "Nothing in the data matches that question (2025-26 regular season)."


@pytest.mark.parametrize("template", ["{player} averaged 35.1", "{team} led", "{} led", "{player"])
def test_refuses_invented_numbers_and_missing_columns(template: str) -> None:
    with pytest.raises(AskError):
        write_sentence(QUESTION, _response(template), _result(["Ann", 30.5]))


def test_allows_numbers_from_the_question() -> None:
    sentence = write_sentence(
        "Who had the most 50-point games?",
        _response("{player} had the most 50-point games"),
        _result(["Ann", 3]),
    )
    assert sentence.startswith("Ann had the most 50-point games")


def test_says_when_the_top_rows_are_tied() -> None:
    response = _response("{player} scored the most, {ppg}", ranked_by="ppg")
    tied = write_sentence(QUESTION, response, _result(["Cunningham", 45], ["Banchero", 45]))
    assert tied == (
        "Cunningham scored the most, 45 (2025-26 regular season). "
        "This is a tie: the table shows who else is level."
    )
    clear = write_sentence(QUESTION, response, _result(["Cunningham", 45], ["Banchero", 44]))
    assert clear == "Cunningham scored the most, 45 (2025-26 regular season)."


def test_refuses_to_rank_by_a_missing_column() -> None:
    with pytest.raises(AskError):
        write_sentence(QUESTION, _response("{player}", ranked_by="pts"), _result(["Ann", 45]))


def test_an_average_of_no_rows_matches_nothing() -> None:
    sentence = write_sentence(QUESTION, _response("Ann averaged {ppg}"), _result(["Ann", None]))
    assert sentence.startswith("Nothing in the data matches that question")


def test_refuses_duplicate_column_names() -> None:
    result = QueryResult(["full_name", "full_name"], [["Ann", "Bulls"]], truncated=False)
    with pytest.raises(AskError):
        write_sentence(QUESTION, _response("{full_name} led"), result)


def test_numbers_must_match_as_a_whole() -> None:
    question = "Who averaged 3.5 assists?"
    with pytest.raises(AskError):
        write_sentence(question, _response("{player} averaged 5.3"), _result(["Ann", 1]))
    write_sentence(question, _response("{player} averaged 3.5"), _result(["Ann", 1]))


@pytest.mark.parametrize("words", ["the 76ers", "3-pointers", "a 3-pointer", "3-point shots"])
def test_allows_numbers_that_are_basketball_words(words: str) -> None:
    write_sentence(QUESTION, _response(f"{{player}} led {words}"), _result(["Ann", 1]))
