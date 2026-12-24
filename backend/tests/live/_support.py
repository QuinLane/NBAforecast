"""Shared helpers for the live tests: synthetic games and a small fitted in-game model.

Not pytest-collected (no ``test_`` prefix). No network, no MLflow, no Redis server.
"""

from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd
from nbaforecast.features.game_state import build_game_state_features, in_game_win_labels
from nbaforecast.models.win_probability.in_game import LightGBMInGameWinProbHead

GAME_ID = "0022500001"


@dataclass(frozen=True)
class FittedModel:
    """Same surface as ``api.model_provider.LoadedHead``, without MLflow."""

    model: Any

    def predict(self, features: pd.DataFrame) -> pd.Series:
        return LightGBMInGameWinProbHead().predict(self.model, features)


def games_row(game_id: str = GAME_ID) -> pd.DataFrame:
    return pd.DataFrame(
        [{"game_id": game_id, "game_date": date(2025, 10, 21), "season_start_year": 2025}]
    )


def synthetic_play_by_play(
    game_id: str = GAME_ID, *, seed: int = 0, overtime: bool = False
) -> pd.DataFrame:
    """One finished game in the stored ``play_by_play`` shape.

    Like the stored data, only scoring events carry a score; every other event has ``None``.
    The home team always wins the overtime version.
    """
    rng = np.random.default_rng(seed)
    home_edge = rng.normal(0.0, 0.08)
    home = away = 0
    rows: list[dict[str, Any]] = []

    def add(period: int, seconds: int, description: str, *, scored: bool) -> None:
        rows.append(
            {
                "game_id": game_id,
                "event_num": len(rows) + 1,
                "period": period,
                "seconds_remaining_period": seconds,
                "home_score": home if scored else None,
                "away_score": away if scored else None,
                "description": description,
            }
        )

    for period in range(1, 5):
        add(period, 720, f"Start of period {period}", scored=True)
        for seconds in range(700, 0, -20):
            if rng.random() < 0.3:
                add(period, seconds, "Missed shot", scored=False)
                continue
            points = int(rng.choice([1, 2, 3]))
            if rng.random() < 0.5 + home_edge:
                home += points
            else:
                away += points
            add(period, seconds, "Made shot", scored=True)
    if overtime:
        home = away = max(home, away)
        add(4, 0, "End of period 4", scored=True)
        add(5, 300, "Start of overtime 1", scored=True)
        home += 3
        add(5, 120, "Made shot", scored=True)
    elif home == away:
        home += 1
        add(4, 1, "Made shot", scored=True)
    add(5 if overtime else 4, 0, "End of game", scored=True)
    return pd.DataFrame(rows)


@lru_cache(maxsize=1)
def fitted_model() -> FittedModel:
    """A small model fitted on 60 synthetic games."""
    ids = [f"train{i}" for i in range(60)]
    play_by_play = pd.concat([synthetic_play_by_play(g, seed=i) for i, g in enumerate(ids)])
    finals = play_by_play.groupby("game_id")[["home_score", "away_score"]].last().reset_index()
    games = finals.assign(game_date=date(2024, 10, 22), season_start_year=2024)
    features = build_game_state_features(games, play_by_play)
    head = LightGBMInGameWinProbHead(n_estimators=40, min_child_samples=20)
    return FittedModel(head.train(features, in_game_win_labels(features, games)).model)
