"""OAuth 2.1 state for MCP clients: registered clients, consent grants and issued tokens.

Codes, consent requests and tokens are stored only as SHA-256 hashes, like API tokens.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mcp_oauth_clients",
        sa.Column("client_id", sa.String(80), primary_key=True),
        sa.Column("client_info", JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "mcp_oauth_grants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        # pending: consent page shown; code: approved and waiting for the token exchange.
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("secret_hash", sa.String(64), nullable=False, unique=True),
        sa.Column(
            "client_id",
            sa.String(80),
            sa.ForeignKey("mcp_oauth_clients.client_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("params", JSONB(), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "mcp_oauth_tokens",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),  # access or refresh
        sa.Column("family", sa.Uuid(), nullable=False),  # revoking one revokes the family
        sa.Column(
            "client_id",
            sa.String(80),
            sa.ForeignKey("mcp_oauth_clients.client_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("scopes", JSONB(), nullable=False),
        sa.Column("resource", sa.Text()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("mcp_oauth_tokens_family", "mcp_oauth_tokens", ["family"])


def downgrade():
    op.drop_table("mcp_oauth_tokens")
    op.drop_table("mcp_oauth_grants")
    op.drop_table("mcp_oauth_clients")
