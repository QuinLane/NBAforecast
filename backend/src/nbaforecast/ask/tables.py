"""The tables a question's query may read."""

ASK_TABLES = frozenset(
    {
        "games",
        "teams",
        "players",
        "player_game_stats",
        "team_game_stats",
        "shots",
        "play_by_play",
        "assists",
    }
)
# The login can read every column of the ask tables except these. shots.event_num is numbered
# differently from the event_num in play_by_play and assists, so joining on it gives wrong answers.
HIDDEN_COLUMNS = {"shots": {"event_num"}}
