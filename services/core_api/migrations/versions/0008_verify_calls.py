"""Verify calls: a notification's answer, and which notification a call session belongs to.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("response", sa.String()))
    op.add_column("notifications", sa.Column("round", sa.Integer(), server_default="1"))
    op.add_column(
        "call_sessions",
        sa.Column(
            "notification_id",
            UUID(as_uuid=True),
            sa.ForeignKey("notifications.id", ondelete="SET NULL"),
        ),
    )


def downgrade() -> None:
    op.drop_column("call_sessions", "notification_id")
    op.drop_column("notifications", "round")
    op.drop_column("notifications", "response")
