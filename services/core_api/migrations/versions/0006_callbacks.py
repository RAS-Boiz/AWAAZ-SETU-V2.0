"""Callbacks: calls the voice agent handed to a person (human fallback).

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "callbacks",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("session_id", sa.String(), nullable=False, unique=True),
        sa.Column("caller_phone", sa.String()),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("transcript", sa.Text()),
        sa.Column(
            "ticket_id", UUID(as_uuid=True), sa.ForeignKey("tickets.id", ondelete="SET NULL")
        ),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("note", sa.Text()),
        sa.Column("done_by", UUID(as_uuid=True), sa.ForeignKey("officers.id", ondelete="SET NULL")),
        sa.Column("done_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_callbacks_status_created", "callbacks", ["status", "created_at"])


def downgrade() -> None:
    op.drop_table("callbacks")
