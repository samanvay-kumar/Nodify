"""Store reviewer instructions and selected context on each task.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-20

Rendered from the task node's config when the task opens, beside the title and form snapshot,
so later edits to the workflow never change what an open task shows. Existing tasks get the
empty defaults.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("instructions", sa.Text(), nullable=False, server_default=""))
    op.add_column(
        "tasks",
        sa.Column(
            "context",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("tasks", "context")
    op.drop_column("tasks", "instructions")
