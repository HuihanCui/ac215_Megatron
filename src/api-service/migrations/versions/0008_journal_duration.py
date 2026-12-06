"""Preserve the duration phrase reported for a workout."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("journal_events", sa.Column("duration_text", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("journal_events", "duration_text")
