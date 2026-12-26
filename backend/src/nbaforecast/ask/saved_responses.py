"""An ``AnswerModel`` that replays saved responses, so the page works without API credits."""

import re
from pathlib import Path

from pydantic import BaseModel, TypeAdapter

from nbaforecast.ask.answer_model import ModelResponse, RefusalResponse

SAVED_RESPONSES_PATH = Path(__file__).parent / "saved_responses.json"

NOT_CONNECTED_REASON = "The AI model isn't connected yet, so only the sample questions work."


class SavedResponse(BaseModel):
    """One entry in the saved-responses file."""

    question: str
    response: ModelResponse


def normalize_question(question: str) -> str:
    """Ignore case, punctuation and extra spaces, so rewordings that only differ there match."""
    without_apostrophes = re.sub("['\u2019]", "", question.casefold())
    return " ".join(re.sub(r"[\W_]+", " ", without_apostrophes).split())


def load_saved_responses(path: Path = SAVED_RESPONSES_PATH) -> list[SavedResponse]:
    """Read and validate the saved-responses file."""
    return TypeAdapter(list[SavedResponse]).validate_json(path.read_bytes())


class SavedResponseModel:
    """Looks questions up in the saved-responses file."""

    def __init__(self, saved: list[SavedResponse]) -> None:
        self._responses: dict[str, ModelResponse] = {}
        for entry in saved:
            key = normalize_question(entry.question)
            if key in self._responses:
                raise ValueError(f"question saved twice: {entry.question!r}")
            self._responses[key] = entry.response

    async def respond(self, question: str) -> ModelResponse:
        saved = self._responses.get(normalize_question(question))
        return saved or RefusalResponse(kind="refusal", reason=NOT_CONNECTED_REASON)
