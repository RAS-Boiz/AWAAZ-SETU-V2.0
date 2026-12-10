"""Contracts v1: landmarks, routing rules, ticket reporters, priority, grouping vectors.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

DIM = 384


def upgrade() -> None:
    op.create_table(
        "landmarks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("city_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False, server_default="landmark"),
        sa.Column("aliases", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("ward_id", sa.String(), nullable=False),
        sa.UniqueConstraint("city_id", "name"),
    )
    op.execute("ALTER TABLE landmarks ADD COLUMN location geography(Point, 4326) NOT NULL")

    op.create_table(
        "routing_rules",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("city_id", sa.String(), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("ward_id", sa.String(), nullable=True),
        sa.Column("department", sa.String(), nullable=False),
        sa.Column("officer_title", sa.String(), nullable=False),
        sa.Column("deadline_days", sa.Integer(), nullable=False),
        sa.Column("deadline_days_if_injury", sa.Integer(), nullable=False),
        sa.UniqueConstraint("city_id", "category", "ward_id"),
    )

    for column in (
        sa.Column("department", sa.String()),
        sa.Column("officer_title", sa.String()),
        sa.Column("deadline_at", sa.DateTime(timezone=True)),
        sa.Column("priority", sa.String(), nullable=False, server_default="normal"),
        sa.Column("injury", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("emergency", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("needs_review", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("summary_en", sa.Text()),
        sa.Column("ward_id", sa.String()),
        sa.Column("landmark_id", sa.Integer(), sa.ForeignKey("landmarks.id")),
        sa.Column("embedding", Vector(DIM)),
    ):
        op.add_column("tickets", column)
    op.execute("ALTER TABLE tickets ADD COLUMN location geography(Point, 4326)")
    op.create_index("ix_tickets_location", "tickets", ["location"], postgresql_using="gist")
    op.execute(
        "CREATE INDEX ix_tickets_embedding ON tickets USING hnsw (embedding vector_cosine_ops)"
    )
    op.create_index("ix_tickets_open_category", "tickets", ["city_id", "category", "status"])

    for column in (
        sa.Column("injury", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("emergency", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("summary_en", sa.Text()),
        sa.Column("landmark_id", sa.Integer(), sa.ForeignKey("landmarks.id")),
        sa.Column("embedding", Vector(DIM)),
    ):
        op.add_column("complaints", column)

    op.create_table(
        "ticket_reporters",
        sa.Column(
            "ticket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tickets.id"),
            primary_key=True,
        ),
        sa.Column(
            "complaint_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("complaints.id"),
            primary_key=True,
            unique=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    # Existing data: week-1 tickets were "demo"; the pilot city is Bengaluru. Every existing
    # complaint becomes its ticket's first reporter, and its GPS point the ticket's location.
    op.execute("UPDATE tickets SET city_id = 'bengaluru' WHERE city_id = 'demo'")
    op.execute(
        "INSERT INTO ticket_reporters (ticket_id, complaint_id, created_at) "
        "SELECT ticket_id, id, created_at FROM complaints ON CONFLICT DO NOTHING"
    )
    op.execute(
        """
        UPDATE tickets t SET location = c.location
        FROM (SELECT DISTINCT ON (ticket_id) ticket_id, location FROM complaints
              WHERE location IS NOT NULL ORDER BY ticket_id, created_at) c
        WHERE t.id = c.ticket_id
        """
    )


def downgrade() -> None:
    op.drop_table("ticket_reporters")
    for name in ("embedding", "landmark_id", "summary_en", "emergency", "injury"):
        op.drop_column("complaints", name)
    op.drop_index("ix_tickets_open_category", table_name="tickets")
    op.execute("DROP INDEX IF EXISTS ix_tickets_embedding")
    op.drop_index("ix_tickets_location", table_name="tickets")
    for name in (
        "location",
        "embedding",
        "landmark_id",
        "ward_id",
        "summary_en",
        "needs_review",
        "emergency",
        "injury",
        "priority",
        "deadline_at",
        "officer_title",
        "department",
    ):
        op.drop_column("tickets", name)
    op.drop_table("routing_rules")
    op.drop_table("landmarks")
