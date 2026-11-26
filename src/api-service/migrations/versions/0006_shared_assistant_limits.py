"""Share bounded assistant rate windows across API replicas."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "assistant_rate_windows",
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("admitted_at", sa.ARRAY(sa.DateTime(timezone=True)), nullable=False),
    )


def downgrade():
    op.drop_table("assistant_rate_windows")
