"""add container held digests

Revision ID: c41d7be09a56
Revises: e7c4a1b90d25
Create Date: 2026-12-23 19:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c41d7be09a56"
down_revision: str | Sequence[str] | None = "e7c4a1b90d25"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("containers") as batch_op:
        batch_op.add_column(sa.Column("held_digests", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("containers") as batch_op:
        batch_op.drop_column("held_digests")
