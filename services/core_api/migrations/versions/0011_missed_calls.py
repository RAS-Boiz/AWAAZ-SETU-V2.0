"""Missed-call intake: missed calls waiting for, or given, a call back.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "missed_calls",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("phone_hash", sa.String(), nullable=False),
        sa.Column("phone_enc", sa.Text(), nullable=False),
        sa.Column("phone_last4", sa.String(), nullable=False),
        sa.Column("call_uuid", sa.String()),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("session_id", sa.String()),
        sa.Column("last_error", sa.Text()),
        sa.Column(
            "scheduled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_missed_calls_phone_hash", "missed_calls", ["phone_hash"])
    op.create_index("ix_missed_calls_status_scheduled", "missed_calls", ["status", "scheduled_at"])
    # One open callback per number: ringing again while we are about to call adds nothing.
    op.create_index(
        "uq_missed_calls_open",
        "missed_calls",
        ["phone_hash"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'sent')"),
    )


def downgrade() -> None:
    op.drop_index("uq_missed_calls_open", table_name="missed_calls")
    op.drop_index("ix_missed_calls_status_scheduled", table_name="missed_calls")
    op.drop_index("ix_missed_calls_phone_hash", table_name="missed_calls")
    op.drop_table("missed_calls")
