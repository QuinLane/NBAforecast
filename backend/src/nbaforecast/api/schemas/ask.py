"""Ask page schemas — a question in, and an answer, a refusal or a question back."""

from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from nbaforecast.ask.answer_model import SeasonType


class AskRequest(BaseModel):
    """One question. Each stands alone; earlier questions aren't remembered."""

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class AskResponse(BaseModel):
    """``status`` says which of the other fields are filled in.

    - ``answered``: ``sentence``, ``columns``, ``rows``, ``truncated``, ``sql``, ``season`` and
      ``season_type``.
    - ``refused``: ``reason``.
    - ``clarify``: ``clarifying_question`` and ``options``, each a complete question to ask instead.
    """

    status: Literal["answered", "refused", "clarify"]
    sentence: str | None = None
    columns: list[str] = []
    rows: list[list[str | int | float | bool | None]] = []
    # True when the query had more rows than are returned.
    truncated: bool = False
    sql: str | None = None
    season: str | None = None
    season_type: SeasonType | None = None
    reason: str | None = None
    clarifying_question: str | None = None
    options: list[str] = []
