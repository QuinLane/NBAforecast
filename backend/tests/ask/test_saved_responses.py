"""Saved responses stand in for the AI model."""

import pytest
from nbaforecast.ask.answer_model import ClarificationResponse, QueryResponse, RefusalResponse
from nbaforecast.ask.saved_responses import (
    NOT_CONNECTED_REASON,
    SavedResponse,
    SavedResponseModel,
    load_saved_responses,
)
from nbaforecast.ask.validation import check_labels, check_query


@pytest.fixture
def model() -> SavedResponseModel:
    return SavedResponseModel(load_saved_responses())


@pytest.mark.parametrize(
    "question",
    [
        "Who averaged the most points?",
        "  who AVERAGED   the most points ",
        "Who averaged the most points?!",
    ],
)
async def test_matches_ignoring_case_punctuation_and_spaces(
    model: SavedResponseModel, question: str
) -> None:
    response = await model.respond(question)
    assert isinstance(response, QueryResponse)
    assert "AVG(s.pts)" in response.sql


async def test_unknown_question_says_the_model_is_not_connected(model: SavedResponseModel) -> None:
    response = await model.respond("Who averaged the fewest points?")
    assert response == RefusalResponse(kind="refusal", reason=NOT_CONNECTED_REASON)


def test_refuses_a_question_saved_twice() -> None:
    refusal = RefusalResponse(kind="refusal", reason="no")
    with pytest.raises(ValueError, match="saved twice"):
        SavedResponseModel(
            [
                SavedResponse(question="Who won?", response=refusal),
                SavedResponse(question="who won", response=refusal),
            ]
        )


def test_every_saved_query_is_allowed_and_applies_its_stated_filters() -> None:
    for saved in load_saved_responses():
        response = saved.response
        if not isinstance(response, QueryResponse):
            continue
        check_query(response.sql)
        check_labels(response)
        assert "'2025-26'" in response.sql, saved.question
        if response.season_type != "Regular Season and Playoffs":
            assert f"'{response.season_type}'" in response.sql, saved.question
        if response.min_games is not None:
            assert f">= {response.min_games}" in response.sql, saved.question


async def test_clarification_options_are_saved_and_answered(model: SavedResponseModel) -> None:
    clarifications = [
        saved.response
        for saved in load_saved_responses()
        if isinstance(saved.response, ClarificationResponse)
    ]
    assert clarifications
    for clarification in clarifications:
        for option in clarification.options:
            assert isinstance(await model.respond(option), QueryResponse), option


def test_the_clutch_sample_states_its_rule() -> None:
    [clutch] = [s.response for s in load_saved_responses() if "clutch" in s.question]
    assert isinstance(clutch, QueryResponse)
    assert "last five minutes of the fourth quarter or overtime" in clutch.answer_template
    assert "within five points before the play" in clutch.answer_template
