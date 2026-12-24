"""The scoring function shared by the stored timeline and the live poller."""

import pytest
from nbaforecast.models.win_probability.timeline import win_probability_points

from tests.live._support import fitted_model, games_row, synthetic_play_by_play


def test_one_point_per_event_with_a_score() -> None:
    pbp = synthetic_play_by_play(overtime=True)
    points = win_probability_points(fitted_model(), games_row(), pbp)
    assert [p.event_num for p in points] == pbp.dropna()["event_num"].tolist()
    assert all(0.0 <= p.home_win_prob <= 1.0 for p in points)


def test_last_only_equals_the_last_point_of_the_full_timeline() -> None:
    pbp = synthetic_play_by_play(overtime=True)
    full = win_probability_points(fitted_model(), games_row(), pbp)
    [last] = win_probability_points(fitted_model(), games_row(), pbp, last_only=True)
    assert last == full[-1]
    assert (last.period, last.clock) == (5, "0:00")


def test_drivers_add_up_to_the_prediction() -> None:
    points = win_probability_points(fitted_model(), games_row(), synthetic_play_by_play())
    baselines = [p.home_win_prob - sum(d.contribution for d in p.drivers) for p in points]
    assert baselines == pytest.approx([baselines[0]] * len(points), abs=1e-6)


def test_no_usable_event_gives_no_points() -> None:
    pbp = synthetic_play_by_play().assign(home_score=None)
    assert win_probability_points(fitted_model(), games_row(), pbp) == []
