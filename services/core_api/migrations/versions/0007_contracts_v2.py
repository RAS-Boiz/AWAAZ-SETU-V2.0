"""Contracts v2: citizens, ticket history, message templates and notifications.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

# Voice templates for notify and verify calls. {ticket} is the spoken ticket number and
# {department} the department's name in the call's language. The Kannada lines need a
# native speaker's check before the first Kannada call goes out.
TEMPLATES = [
    (
        "notify_in_progress",
        "hi-IN",
        "नमस्ते, यह आवाज़ सेतु से कॉल है। आपकी शिकायत, टिकट नंबर {ticket}, "
        "पर {department} ने काम शुरू कर दिया है।",
    ),
    (
        "notify_resolved",
        "hi-IN",
        "नमस्ते, यह आवाज़ सेतु से कॉल है। {department} के अनुसार आपकी शिकायत, "
        "टिकट नंबर {ticket}, हल कर दी गई है।",
    ),
    (
        "verify_question",
        "hi-IN",
        "क्या समस्या सच में ठीक हो गई है? अगर हाँ, तो 1 दबाइए या हाँ बोलिए। "
        "अगर नहीं, तो 2 दबाइए या नहीं बोलिए।",
    ),
    (
        "notify_in_progress",
        "kn-IN",
        "ನಮಸ್ಕಾರ, ಇದು ಆವಾಜ್ ಸೇತು ಕರೆ. ನಿಮ್ಮ ದೂರು, ಟಿಕೆಟ್ ಸಂಖ್ಯೆ {ticket}, ಮೇಲೆ {department} ಕೆಲಸ ಆರಂಭಿಸಿದೆ.",
    ),
    (
        "notify_resolved",
        "kn-IN",
        "ನಮಸ್ಕಾರ, ಇದು ಆವಾಜ್ ಸೇತು ಕರೆ. {department} ಪ್ರಕಾರ ನಿಮ್ಮ ದೂರು, ಟಿಕೆಟ್ ಸಂಖ್ಯೆ {ticket}, ಪರಿಹರಿಸಲಾಗಿದೆ.",
    ),
    (
        "verify_question",
        "kn-IN",
        "ಸಮಸ್ಯೆ ನಿಜವಾಗಿಯೂ ಸರಿಯಾಗಿದೆಯೇ? ಹೌದು ಎಂದರೆ 1 ಒತ್ತಿ ಅಥವಾ ಹೌದು ಎನ್ನಿ. ಇಲ್ಲ ಎಂದರೆ 2 ಒತ್ತಿ ಅಥವಾ ಇಲ್ಲ ಎನ್ನಿ.",
    ),
]


def _now() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    op.create_table(
        "citizens",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("phone_hash", sa.String(), nullable=False, unique=True),
        sa.Column("phone_enc", sa.Text(), nullable=False),
        sa.Column("phone_last4", sa.String(), nullable=False),
        sa.Column("lang", sa.String(), nullable=False, server_default="hi-IN"),
        sa.Column("consent_at", sa.DateTime(timezone=True)),
        sa.Column("do_not_contact", sa.Boolean(), nullable=False, server_default="false"),
        _now(),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.add_column(
        "complaints",
        sa.Column(
            "citizen_id", UUID(as_uuid=True), sa.ForeignKey("citizens.id", ondelete="SET NULL")
        ),
    )
    op.create_index("ix_complaints_citizen_id", "complaints", ["citizen_id"])

    op.create_table(
        "ticket_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "ticket_id",
            UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("actor_kind", sa.String(), nullable=False, server_default="system"),
        sa.Column(
            "actor_officer_id",
            UUID(as_uuid=True),
            sa.ForeignKey("officers.id", ondelete="SET NULL"),
        ),
        sa.Column("from_status", sa.String()),
        sa.Column("to_status", sa.String()),
        sa.Column("note_code", sa.String()),
        sa.Column("note", sa.Text()),
        sa.Column("photo_key", sa.String()),
        sa.Column("data", JSONB(), nullable=False, server_default="{}"),
        _now(),
    )
    op.create_index("ix_ticket_events_ticket_created", "ticket_events", ["ticket_id", "created_at"])

    templates = op.create_table(
        "message_templates",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("lang", sa.String(), nullable=False),
        sa.Column("channel", sa.String(), nullable=False, server_default="voice"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default="true"),
        _now(),
        sa.UniqueConstraint("key", "lang", "channel", "version"),
    )
    op.bulk_insert(
        templates,
        [{"key": k, "lang": lang, "channel": "voice", "body": b} for k, lang, b in TEMPLATES],
    )

    op.create_table(
        "notifications",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "ticket_id",
            UUID(as_uuid=True),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "citizen_id",
            UUID(as_uuid=True),
            sa.ForeignKey("citizens.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("template_key", sa.String(), nullable=False),
        sa.Column("lang", sa.String(), nullable=False),
        sa.Column("channel", sa.String(), nullable=False, server_default="voice"),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("dedupe_key", sa.String(), nullable=False, unique=True),
        sa.Column("session_id", sa.String()),
        sa.Column("last_error", sa.Text()),
        sa.Column(
            "scheduled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        _now(),
    )
    op.create_index("ix_notifications_ticket_id", "notifications", ["ticket_id"])
    op.create_index(
        "ix_notifications_status_scheduled", "notifications", ["status", "scheduled_at"]
    )


def downgrade() -> None:
    op.drop_table("notifications")
    op.drop_table("message_templates")
    op.drop_table("ticket_events")
    op.drop_index("ix_complaints_citizen_id", table_name="complaints")
    op.drop_column("complaints", "citizen_id")
    op.drop_table("citizens")
