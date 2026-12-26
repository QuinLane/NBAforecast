"""What can go wrong between a question and its answer."""

from nbaforecast.errors import NbaForecastError


class AskError(NbaForecastError):
    """The question can't be answered. The message is shown to the user."""


class AskUnavailableError(NbaForecastError):
    """The ask database login is missing or can't connect."""
