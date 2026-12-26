"""The interface to whatever turns a question into SQL: saved responses now, Haiku later.

The model never states a result. It writes a query and a sentence with ``{column}`` gaps, and the
gaps are filled from the query's first row.
"""

from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, Field

SeasonType = Literal["Regular Season", "Playoffs", "Regular Season and Playoffs"]


class QueryResponse(BaseModel):
    """The question can be answered by running ``sql``."""

    kind: Literal["query"]
    sql: str
    # e.g. "{player} averaged the most points, {points_per_game}". The season type and minimum
    # games are added after it, so it shouldn't mention them.
    answer_template: str
    season_type: SeasonType = "Regular Season"
    # The games filter the query applies, so the answer can say so. None when it has none.
    min_games: int | None = None
    # The column that decides the first row in a "who had the most" question, so a tie can be
    # pointed out. The query must then return more than one row, or a tie can't be seen.
    ranked_by: str | None = None


class RefusalResponse(BaseModel):
    """The data can't answer the question."""

    kind: Literal["refusal"]
    reason: str


class ClarificationResponse(BaseModel):
    """The question is ambiguous, e.g. a name that matches two players."""

    kind: Literal["clarification"]
    question: str
    # Each option is a complete question, because questions stand alone (no follow-ups).
    options: list[str] = Field(min_length=2)


ModelResponse = Annotated[
    QueryResponse | RefusalResponse | ClarificationResponse, Field(discriminator="kind")
]


class AnswerModel(Protocol):
    """Question in, structured response out."""

    async def respond(self, question: str) -> ModelResponse: ...
