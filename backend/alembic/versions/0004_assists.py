"""assists: who passed to whom on each assisted basket

play_by_play names the passer only in its description text, so the resolved player ids get
their own table. It is filled by ``python -m nbaforecast.ingestion.assists``.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "assists",
        sa.Column("game_id", sa.String(20), nullable=False),
        sa.Column("event_num", sa.Integer(), nullable=False),
        sa.Column("team_id", sa.BigInteger(), nullable=False),
        sa.Column("passer_id", sa.BigInteger(), nullable=False),
        sa.Column("scorer_id", sa.BigInteger(), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("game_id", "event_num", name="pk_assists"),
        sa.ForeignKeyConstraint(["game_id"], ["games.game_id"], name="fk_assists_game_id_games"),
        sa.ForeignKeyConstraint(["team_id"], ["teams.team_id"], name="fk_assists_team_id_teams"),
        sa.ForeignKeyConstraint(
            ["passer_id"], ["players.player_id"], name="fk_assists_passer_id_players"
        ),
        sa.ForeignKeyConstraint(
            ["scorer_id"], ["players.player_id"], name="fk_assists_scorer_id_players"
        ),
    )
    op.create_index("ix_assists_passer_id", "assists", ["passer_id"])
    op.create_index("ix_assists_scorer_id", "assists", ["scorer_id"])


def downgrade() -> None:
    op.drop_table("assists")
