"""Officer roles, the wards each officer covers, and a ticket's assigned ward.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

ROLES = "('admin', 'supervisor', 'ward_officer', 'callback_agent')"


def upgrade() -> None:
    # Officers created before roles worked across every ward: they become supervisors.
    op.execute("UPDATE officers SET role = 'supervisor' WHERE role NOT IN " + ROLES)
    op.alter_column("officers", "role", server_default="ward_officer")
    op.create_check_constraint("ck_officers_role", "officers", "role IN " + ROLES)

    op.create_table(
        "officer_wards",
        sa.Column(
            "officer_id",
            UUID(as_uuid=True),
            sa.ForeignKey("officers.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("corporation", sa.Text(), primary_key=True),
        sa.Column("number", sa.Integer(), primary_key=True),
    )
    op.create_index("ix_officer_wards_ward", "officer_wards", ["corporation", "number"])

    # A ward decided when the ticket was written (landmark) or by an officer. NULL means the
    # ward comes from the first report's GPS fix or map pin, worked out when it is read.
    op.add_column("tickets", sa.Column("ward_corporation", sa.Text()))
    op.add_column("tickets", sa.Column("ward_number", sa.Integer()))
    op.add_column("tickets", sa.Column("ward_source", sa.Text()))
    op.create_check_constraint(
        "ck_tickets_ward_complete",
        "tickets",
        "(ward_corporation IS NULL) = (ward_number IS NULL)"
        " AND (ward_corporation IS NULL) = (ward_source IS NULL)",
    )
    op.create_index("ix_tickets_ward", "tickets", ["ward_corporation", "ward_number"])


def downgrade() -> None:
    op.drop_index("ix_tickets_ward", table_name="tickets")
    op.drop_constraint("ck_tickets_ward_complete", "tickets", type_="check")
    op.drop_column("tickets", "ward_source")
    op.drop_column("tickets", "ward_number")
    op.drop_column("tickets", "ward_corporation")
    op.drop_table("officer_wards")
    op.drop_constraint("ck_officers_role", "officers", type_="check")
    op.alter_column("officers", "role", server_default=None)
    op.execute("UPDATE officers SET role = 'officer' WHERE role NOT IN ('admin')")
