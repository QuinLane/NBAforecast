"""Write the answer sentence from real query results."""

import re
from string import Formatter

from nbaforecast.ask.answer_model import QueryResponse
from nbaforecast.ask.database import QueryResult
from nbaforecast.ask.errors import AskError

# The only season loaded (plans/ask-page.md).
SEASON = "2025-26"

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_NUMBER_WORDS = re.compile(r"\b76ers\b|\b[23]-point(?:er)?s?\b", re.IGNORECASE)


def write_sentence(question: str, response: QueryResponse, result: QueryResult) -> str:
    """Fill the template from the first row, say which games were counted and point out a tie.

    Raises ``AskError`` if the template names a missing column, or states a number itself that
    isn't in the question, or if two columns share a name.
    """
    if len(set(result.columns)) != len(result.columns):
        raise _unusable()
    text = None
    if result.rows:
        first_row = dict(zip(result.columns, result.rows[0], strict=True))
        text = _fill(question, response.answer_template, first_row)
    tied = text is not None and _is_tied(response.ranked_by, result)
    if text is None:
        text = "Nothing in the data matches that question"

    scope = f"{SEASON} {response.season_type.lower()}"
    if response.min_games is not None:
        scope += f", minimum {response.min_games} games"
    sentence = f"{text.rstrip('.')} ({scope})."
    return f"{sentence} This is a tie: the table shows who else is level." if tied else sentence


def _unusable() -> AskError:
    return AskError("The answer to this question couldn't be put into words.")


def _is_tied(ranked_by: str | None, result: QueryResult) -> bool:
    if ranked_by is None:
        return False
    if ranked_by not in result.columns:
        raise _unusable()
    values = [row[result.columns.index(ranked_by)] for row in result.rows[:2]]
    return len(values) == 2 and values[0] == values[1]


def _numbers(text: str) -> set[str]:
    """The whole numbers and decimals in a text, leaving out words like ``76ers``."""
    return set(_NUMBER.findall(_NUMBER_WORDS.sub("", text)))


def _fill(
    question: str, template: str, first_row: dict[str, str | int | float | bool | None]
) -> str | None:
    """The filled template, or ``None`` if a value it needs is missing (an average of no games)."""
    question_numbers = _numbers(question)
    text = ""
    try:
        pieces = list(Formatter().parse(template))
    except ValueError as exc:
        raise _unusable() from exc
    for literal, column, _, _ in pieces:
        if not _numbers(literal) <= question_numbers:
            raise _unusable()
        text += literal
        if column is not None:
            if column not in first_row:
                raise _unusable()
            if first_row[column] is None:
                return None
            text += str(first_row[column])
    return text
