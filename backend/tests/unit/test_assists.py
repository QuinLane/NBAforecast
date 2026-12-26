"""Assist parsing: from the text of a made shot to the passer's player id."""

import pytest
from nbaforecast.ingestion.assists import (
    AssistedPlay,
    Teammate,
    build_assists,
    resolve_passer,
    shot_points,
)

SCORER = Teammate(99, "Chet Holmgren", 0)


def _play(passer: str, count: int = 1) -> str:
    return f"Holmgren 1' Cutting Layup Shot (2 PTS) ({passer} {count} AST)"


def _resolve(passer: str, *teammates: Teammate, count: int = 1) -> int | None:
    return resolve_passer(_play(passer, count), [SCORER, *teammates], scorer_id=99)


@pytest.mark.parametrize(
    ("passer", "full_name"),
    [
        ("Dort", "Luguentz Dort"),
        ("Doncic", "Luka Dončić"),
        ("Porzingis", "Kristaps Porziņģis"),
        ("Gilgeous-Alexander", "Shai Gilgeous-Alexander"),
        ("O'Neale", "Royce O'Neale"),
        ("da Silva", "Tristan da Silva"),
        ("Jones Garcia", "David Jones Garcia"),
        ("Niederhauser", "Yanic Konan Niederhäuser"),
        ("Hardaway Jr.", "Tim Hardaway Jr."),
        ("Payton II", "Gary Payton II"),
        # The suffix is missing on one side only.
        ("Hardaway", "Tim Hardaway Jr."),
        ("Bagley III", "Marvin Bagley"),
    ],
)
def test_resolves_name_styles(passer: str, full_name: str) -> None:
    assert _resolve(passer, Teammate(1, full_name, 3), Teammate(2, "Isaiah Joe", 3)) == 1


@pytest.mark.parametrize(
    ("passer", "expected"),
    [("Jal. Williams", 1), ("Jay. Williams", 2), ("K. Williams", 3)],
)
def test_initials_tell_teammates_apart(passer: str, expected: int) -> None:
    williamses = [
        Teammate(1, "Jalen Williams", 5),
        Teammate(2, "Jaylin Williams", 5),
        Teammate(3, "Kenrich Williams", 5),
    ]
    assert _resolve(passer, *williamses) == expected


def test_suffix_tells_teammates_apart() -> None:
    carters = [Teammate(1, "Jevon Carter", 5), Teammate(2, "Wendell Carter Jr.", 5)]
    assert _resolve("Carter", *carters) == 1
    assert _resolve("Carter Jr.", *carters) == 2


def test_part_of_a_hyphenated_name_does_not_match() -> None:
    assert _resolve("Smith", Teammate(1, "Dorian Finney-Smith", 5)) is None


def test_running_count_settles_an_ambiguous_name() -> None:
    joneses = [Teammate(1, "Tyus Jones", 6), Teammate(2, "Spencer Jones", 1)]
    assert _resolve("Jones", *joneses, count=2) == 1


def test_still_ambiguous_name_is_not_guessed() -> None:
    joneses = [Teammate(1, "Tyus Jones", 6), Teammate(2, "Spencer Jones", 4)]
    assert _resolve("Jones", *joneses, count=2) is None


def test_a_player_with_too_few_assists_is_not_the_passer() -> None:
    assert _resolve("Dort", Teammate(1, "Luguentz Dort", 1), count=2) is None


def test_a_different_suffix_is_a_different_player() -> None:
    assert _resolve("Payton II", Teammate(1, "Gary Payton III", 3)) is None


def test_scorer_cannot_assist_themselves() -> None:
    holmgrens = [Teammate(1, "Other Holmgren", 2)]
    assert _resolve("Holmgren", *holmgrens) == 1


def test_no_assist_or_unknown_name_is_unresolved() -> None:
    unassisted = "Holmgren 1' Cutting Layup Shot (2 PTS)"
    assert resolve_passer(unassisted, [SCORER], scorer_id=99) is None
    assert _resolve("Nobody", Teammate(1, "Luguentz Dort", 3)) is None


def test_shot_points() -> None:
    assert shot_points("Smith Jr. 26' 3PT Jump Shot (5 PTS) (Thompson 2 AST)") == 3
    # The number before PTS is the scorer's running total, not the value of the shot.
    assert shot_points("Holmgren 1' Cutting Layup Shot (3 PTS) (Dort 1 AST)") == 2


def test_build_assists_matches_only_teammates_in_that_game() -> None:
    players = {
        ("g1", 10): [SCORER, Teammate(1, "Luguentz Dort", 1)],
        ("g1", 20): [Teammate(2, "Other Dort", 0)],
        ("g2", 10): [SCORER, Teammate(3, "Cason Wallace", 0)],
    }
    plays = [
        AssistedPlay("g1", 7, 10, 99, _play("Dort")),
        AssistedPlay("g2", 8, 10, 99, _play("Dort")),
    ]

    result = build_assists(plays, players)

    assert result.rows == [
        {
            "game_id": "g1",
            "event_num": 7,
            "team_id": 10,
            "passer_id": 1,
            "scorer_id": 99,
            "points": 2,
        }
    ]
    assert result.unresolved == [plays[1]]
    assert result.mismatches == []


def test_build_assists_reports_box_score_mismatches() -> None:
    players = {("g1", 10): [SCORER, Teammate(1, "Luguentz Dort", 2)]}
    plays = [AssistedPlay("g1", 7, 10, 99, _play("Dort"))]

    [mismatch] = build_assists(plays, players).mismatches

    assert (mismatch.game_id, mismatch.player_id) == ("g1", 1)
    assert (mismatch.from_plays, mismatch.box_score) == (1, 2)
