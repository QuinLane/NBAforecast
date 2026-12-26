"""Ask service — question → model response → query → sentence (plans/ask-page.md)."""

from nbaforecast.api.schemas.ask import AskResponse
from nbaforecast.ask.answer_model import AnswerModel, ClarificationResponse, RefusalResponse
from nbaforecast.ask.database import AskDatabase
from nbaforecast.ask.errors import AskError
from nbaforecast.ask.sentence import SEASON, write_sentence
from nbaforecast.ask.validation import check_labels


async def answer_question(
    question: str, *, model: AnswerModel, database: AskDatabase
) -> AskResponse:
    """``POST /ask`` — raises ``AskUnavailableError`` if the database can't be reached."""
    response = await model.respond(question)
    if isinstance(response, RefusalResponse):
        return AskResponse(status="refused", reason=response.reason)
    if isinstance(response, ClarificationResponse):
        return AskResponse(
            status="clarify", clarifying_question=response.question, options=response.options
        )

    try:
        check_labels(response)
        result = await database.run(response.sql)
        sentence = write_sentence(question, response, result)
    except AskError as exc:
        return AskResponse(status="refused", reason=str(exc))
    return AskResponse(
        status="answered",
        sentence=sentence,
        columns=result.columns,
        rows=result.rows,
        truncated=result.truncated,
        sql=response.sql,
        season=SEASON,
        season_type=response.season_type,
    )
