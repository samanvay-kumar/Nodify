"""Drop workflow_runs.poll_token_hash: poll tokens are derived, not stored.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19

The token is base64url(HMAC-SHA256(POLL_TOKEN_SECRET, run_id)), so a duplicate trigger can
return the same working token (ARCHITECTURE §8).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("workflow_runs", "poll_token_hash")


def downgrade() -> None:
    # Existing runs get an empty hash, which no token matches.
    op.add_column(
        "workflow_runs",
        sa.Column("poll_token_hash", sa.Text(), nullable=False, server_default=""),
    )
    op.alter_column("workflow_runs", "poll_token_hash", server_default=None)
