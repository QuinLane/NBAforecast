"""Turns play-by-play into win-probability points: the maths shared by stored and live games.

The game page replays a finished game's stored play-by-play and the live poller scores the newest
event of a game in progress. Both go through :func:`win_probability_points`, so the same game
state always gives the same probability and the same drivers.
"""

from typing import Any, Protocol

import numpy as np
import pandas as pd
import shap
from pydantic import BaseModel

from nbaforecast.features.game_state import build_game_state_features
from nbaforecast.models.win_probability.in_game import design_matrix

_FEATURE_LABELS = {
    "score_margin": "Score margin",
    "seconds_remaining": "Time remaining",
    "period": "Period",
}


class WinProbabilityDriver(BaseModel):
    """One factor moving the in-game win probability at a moment (thinking panel)."""

    label: str  # humanized, e.g. "Score margin"
    value: str  # formatted current value, e.g. "+6" or "Q4 · 9:28"
    contribution: float  # probability points this factor adds/removes at this moment
    direction: str  # "up" | "down"


class WinProbabilityPoint(BaseModel):
    """One moment on the in-game win-probability timeline (one play-by-play event)."""

    event_num: int
    period: int
    clock: str  # game clock in the period, "MM:SS"
    seconds_remaining: int  # total seconds left in the game — the timeline x-axis
    home_score: int
    away_score: int
    home_win_prob: float
    description: str | None
    drivers: list[WinProbabilityDriver]


class LoadedWinProbabilityModel(Protocol):
    """A fitted in-game head, as ``ModelProvider.get("in_game_win")`` returns it."""

    @property
    def model(self) -> Any: ...

    def predict(self, features: pd.DataFrame) -> pd.Series: ...


def format_clock(seconds_in_period: float | None) -> str:
    """Game clock 'M:SS' from seconds left in the period (blank when unknown)."""
    if seconds_in_period is None or pd.isna(seconds_in_period):
        return ""
    total = int(seconds_in_period)
    return f"{total // 60}:{total % 60:02d}"


def format_feature(column: str, value: float) -> str:
    """Human-readable value of one game-state feature."""
    if column == "score_margin":
        return f"{int(value):+d}"
    if column == "period":
        period = int(value)
        return f"OT{period - 4}" if period > 4 else f"Q{period}"
    total = int(value)  # seconds_remaining
    return f"{total // 60}:{total % 60:02d} left"


def win_probability_drivers(
    shap_row: np.ndarray, columns: list[str], feature_row: pd.Series, baseline_log_odds: float
) -> list[WinProbabilityDriver]:
    """Per-moment drivers in probability points, via the same telescoping logistic mapping the
    game-page explainer uses (so ``sum(contributions)`` matches ``prediction - baseline``)."""
    order = np.argsort(-np.abs(shap_row))
    running = baseline_log_odds
    drivers: list[WinProbabilityDriver] = []
    for i in order:
        prev = 1.0 / (1.0 + np.exp(-running))
        running += float(shap_row[i])
        new = 1.0 / (1.0 + np.exp(-running))
        drivers.append(
            WinProbabilityDriver(
                label=_FEATURE_LABELS[columns[i]],
                value=format_feature(columns[i], float(feature_row[columns[i]])),
                contribution=float(new - prev),
                direction="up" if new >= prev else "down",
            )
        )
    return drivers


def win_probability_points(
    loaded: LoadedWinProbabilityModel,
    games: pd.DataFrame,
    play_by_play: pd.DataFrame,
    *,
    last_only: bool = False,
) -> list[WinProbabilityPoint]:
    """Score one game's play-by-play, one point per usable event in ``event_num`` order.

    Args:
        loaded: The fitted in-game head.
        games: One row with ``game_id``, ``game_date`` and ``season_start_year``.
        play_by_play: That game's events, in the stored ``play_by_play`` column names.
        last_only: Score only the newest usable event (what a live update needs).

    Returns:
        The points, or an empty list when no event has both a score and a clock.
    """
    features = build_game_state_features(games, play_by_play).sort_values("event_num")
    if last_only:
        features = features.tail(1)
    features = features.reset_index(drop=True)
    if features.empty:
        return []

    probs = loaded.predict(features).to_numpy()

    design = design_matrix(features)
    model = loaded.model
    explainer = model.get("explainer") or shap.TreeExplainer(model["booster"])
    raw_shap = explainer.shap_values(design)
    shap_matrix = np.asarray(raw_shap[1] if isinstance(raw_shap, list) else raw_shap)
    baseline = float(np.asarray(explainer.expected_value).reshape(-1)[-1])

    columns = list(design.columns)
    descriptions = play_by_play.set_index("event_num")["description"]
    points: list[WinProbabilityPoint] = []
    for i in range(len(features)):
        row = features.iloc[i]
        event_num = int(row["event_num"])
        period = int(row["period"])
        seconds_remaining = int(row["seconds_remaining"])
        # Clock within the period: strip the not-yet-played regulation periods back off.
        in_period = seconds_remaining - (4 - period) * 60 * 12 if period <= 4 else seconds_remaining
        description = descriptions.loc[event_num]
        points.append(
            WinProbabilityPoint(
                event_num=event_num,
                period=period,
                clock=format_clock(in_period),
                seconds_remaining=seconds_remaining,
                home_score=int(row["home_score"]),
                away_score=int(row["away_score"]),
                home_win_prob=float(probs[i]),
                description=None if pd.isna(description) else str(description),
                drivers=win_probability_drivers(shap_matrix[i], columns, row, baseline),
            )
        )
    return points
