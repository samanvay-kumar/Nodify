"""Track AI Architect conversation turns.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-20

``revision`` is bumped by every stored turn. A turn reads it before the model call (no
transaction is held while the model answers) and stores only if it is unchanged, so two
concurrent messages cannot interleave. ``updated_at`` orders a user's conversations.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_sessions", sa.Column("revision", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "ai_sessions",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )


def downgrade() -> None:
    op.drop_column("ai_sessions", "updated_at")
    op.drop_column("ai_sessions", "revision")
