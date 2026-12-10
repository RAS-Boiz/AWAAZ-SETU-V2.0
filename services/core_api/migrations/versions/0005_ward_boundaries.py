"""Store Bengaluru ward boundaries and GPS accuracy.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("complaints", sa.Column("location_accuracy_m", sa.Float()))
    op.execute("""
        CREATE TABLE bengaluru_wards (
            corporation text NOT NULL,
            number integer NOT NULL CHECK (number > 0),
            name text NOT NULL,
            name_kn text NOT NULL,
            boundary_version text NOT NULL,
            source_url text NOT NULL,
            boundary geometry(MultiPolygon, 4326) NOT NULL,
            PRIMARY KEY (corporation, number),
            CHECK (ST_IsValid(boundary) AND NOT ST_IsEmpty(boundary))
        )
    """)
    op.create_index(
        "ix_bengaluru_wards_boundary", "bengaluru_wards", ["boundary"], postgresql_using="gist"
    )


def downgrade() -> None:
    op.drop_table("bengaluru_wards")
    op.drop_column("complaints", "location_accuracy_m")
