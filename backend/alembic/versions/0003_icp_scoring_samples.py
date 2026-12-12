"""ICP scoring samples and stability flags

Revision ID: 0003
Revises: 0002
"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for col in ("samples", "flags"):
        op.add_column("icp_assessments", sa.Column(col, postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                                                   server_default=sa.text("'[]'::jsonb")))


def downgrade() -> None:
    op.drop_column("icp_assessments", "flags")
    op.drop_column("icp_assessments", "samples")
