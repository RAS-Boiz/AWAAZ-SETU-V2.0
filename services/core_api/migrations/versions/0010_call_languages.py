"""Voice templates for English, Tamil and Telugu calls (Hindi and Kannada came with 0007).

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

# {ticket} is the spoken ticket number and {department} the department's name in the call's
# language. The Tamil and Telugu lines need a native speaker's check before a public launch.
TEMPLATES = [
    (
        "notify_in_progress",
        "en-IN",
        "Hello, this is a call from Awaaz Setu. The {department} has started work on your "
        "complaint, ticket number {ticket}.",
    ),
    (
        "notify_resolved",
        "en-IN",
        "Hello, this is a call from Awaaz Setu. According to the {department}, your complaint, "
        "ticket number {ticket}, has been resolved.",
    ),
    (
        "verify_question",
        "en-IN",
        "Is the problem really fixed? If yes, press 1 or say yes. If not, press 2 or say no.",
    ),
    (
        "notify_in_progress",
        "ta-IN",
        "வணக்கம், இது ஆவாஸ் சேது அழைப்பு. உங்கள் புகார், டிக்கெட் எண் {ticket}, மீது "
        "{department} பணியைத் தொடங்கியுள்ளது.",
    ),
    (
        "notify_resolved",
        "ta-IN",
        "வணக்கம், இது ஆவாஸ் சேது அழைப்பு. {department} தகவலின்படி, உங்கள் புகார், "
        "டிக்கெட் எண் {ticket}, தீர்க்கப்பட்டுள்ளது.",
    ),
    (
        "verify_question",
        "ta-IN",
        "பிரச்சனை உண்மையில் சரியாகிவிட்டதா? ஆம் என்றால் 1 அழுத்தவும் அல்லது ஆம் என்று "
        "சொல்லுங்கள். இல்லை என்றால் 2 அழுத்தவும் அல்லது இல்லை என்று சொல்லுங்கள்.",
    ),
    (
        "notify_in_progress",
        "te-IN",
        "నమస్కారం, ఇది ఆవాజ్ సేతు నుండి కాల్. మీ ఫిర్యాదు, టికెట్ నంబర్ {ticket}, పై {department} పని ప్రారంభించింది.",
    ),
    (
        "notify_resolved",
        "te-IN",
        "నమస్కారం, ఇది ఆవాజ్ సేతు నుండి కాల్. {department} ప్రకారం, మీ ఫిర్యాదు, టికెట్ నంబర్ {ticket}, పరిష్కరించబడింది.",
    ),
    (
        "verify_question",
        "te-IN",
        "సమస్య నిజంగా పరిష్కారమైందా? అవును అయితే 1 నొక్కండి లేదా అవును అని చెప్పండి. కాకపోతే 2 నొక్కండి లేదా కాదు అని చెప్పండి.",
    ),
]


def upgrade() -> None:
    templates = sa.table(
        "message_templates",
        sa.column("key", sa.String),
        sa.column("lang", sa.String),
        sa.column("channel", sa.String),
        sa.column("body", sa.Text),
    )
    op.bulk_insert(
        templates,
        [{"key": k, "lang": lang, "channel": "voice", "body": b} for k, lang, b in TEMPLATES],
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM message_templates WHERE channel = 'voice' "
        "AND lang IN ('en-IN', 'ta-IN', 'te-IN') AND version = 1"
    )
