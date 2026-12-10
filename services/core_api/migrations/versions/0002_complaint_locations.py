"""Store complaint locations.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE complaints ADD COLUMN location geography(Point, 4326)")
    op.add_column("complaints", sa.Column("location_text", sa.Text()))
    op.add_column(
        "complaints",
        sa.Column("location_source", sa.String(), nullable=False, server_default="none"),
    )
    op.create_index("ix_complaints_location", "complaints", ["location"], postgresql_using="gist")


def downgrade() -> None:
    op.drop_index("ix_complaints_location", table_name="complaints")
    op.drop_column("complaints", "location_source")
    op.drop_column("complaints", "location_text")
    op.drop_column("complaints", "location")
