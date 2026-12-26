"""Ask router — plain-English questions about the loaded season (plans/ask-page.md)."""

from fastapi import APIRouter, Depends, HTTPException

from nbaforecast.api import services
from nbaforecast.api.deps import get_answer_model, get_ask_database
from nbaforecast.api.schemas.ask import AskRequest, AskResponse
from nbaforecast.api.schemas.common import ErrorResponse
from nbaforecast.ask.answer_model import AnswerModel
from nbaforecast.ask.database import AskDatabase
from nbaforecast.ask.errors import AskUnavailableError

router = APIRouter(prefix="/ask", tags=["ask"])


@router.post("", response_model=AskResponse, responses={503: {"model": ErrorResponse}})
async def ask(
    request: AskRequest,
    model: AnswerModel = Depends(get_answer_model),
    database: AskDatabase = Depends(get_ask_database),
) -> AskResponse:
    try:
        return await services.ask.answer_question(request.question, model=model, database=database)
    except AskUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
