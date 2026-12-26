"""scope stake constraints to exact odds snapshots

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-08-24 22:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e2f3a4b5c6d7"
down_revision: str | Sequence[str] | None = "d1e2f3a4b5c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("bookmaker_constraints") as batch_op:
        batch_op.add_column(sa.Column("odds_snapshot_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_bookmaker_constraints_odds_snapshot_id",
            "odds_snapshots",
            ["odds_snapshot_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_index(
            "ix_bookmaker_constraints_odds_snapshot_id",
            ["odds_snapshot_id"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("bookmaker_constraints") as batch_op:
        batch_op.drop_index("ix_bookmaker_constraints_odds_snapshot_id")
        batch_op.drop_constraint(
            "fk_bookmaker_constraints_odds_snapshot_id",
            type_="foreignkey",
        )
        batch_op.drop_column("odds_snapshot_id")
