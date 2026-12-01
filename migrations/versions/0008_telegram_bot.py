"""The Telegram bot's tables: signals, events, messages, send attempts, settings.

They're in their own schema, so the research and MCP logins can't read them.
Nothing here depends on one coin, a target or a timeframe, so later kinds of
signal, such as weekly portfolios, can use the same tables.

Downgrading deletes the bot's whole log, so back up the database first.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TIME = sa.DateTime(timezone=True)
TABLES = ("settings", "send_attempts", "messages", "signal_events", "signals")


def upgrade() -> None:
    op.execute("CREATE SCHEMA bot")
    op.create_table(
        "signals",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("strategy", sa.Text, nullable=False),
        sa.Column("variant", sa.Text, nullable=False),
        sa.Column("timeframe", sa.Text, nullable=False),
        sa.Column("subject", sa.Text, nullable=False),
        sa.Column("decision_time", TIME, nullable=False),
        sa.Column("valid_until", TIME, nullable=False),
        sa.Column("labelled", sa.Boolean, nullable=False),
        sa.Column("regime", sa.Text, nullable=False),
        sa.Column("result", sa.Text, nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("data", JSONB, nullable=False),
        sa.Column("plan", JSONB, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("state", JSONB, nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("created_at", TIME, nullable=False),
        sa.Column("updated_at", TIME, nullable=False),
        sa.UniqueConstraint("strategy", "subject", "decision_time"),
        schema="bot",
    )
    op.create_table(
        "signal_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("signal_id", sa.Text, sa.ForeignKey("bot.signals.id"), nullable=False),
        sa.Column("event_key", sa.Text, nullable=False),
        sa.Column("type", sa.Text, nullable=False),
        sa.Column("at", TIME, nullable=False),
        sa.Column("known_at", TIME, nullable=False),
        sa.Column("price", sa.Float),
        sa.Column("source", sa.Text),
        sa.Column("details", JSONB, nullable=False),
        sa.UniqueConstraint("signal_id", "event_key"),
        schema="bot",
    )
    op.create_table(
        "messages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("key", sa.Text, nullable=False, unique=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("signal_id", sa.Text, sa.ForeignKey("bot.signals.id")),
        sa.Column("reply_to", sa.Text),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("content_hash", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("expires_at", TIME),
        sa.Column("created_at", TIME, nullable=False),
        sa.Column("finished_at", TIME),
        sa.Column("telegram_message_id", sa.Integer),
        schema="bot",
    )
    op.create_table(
        "send_attempts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "message_id", sa.Integer, sa.ForeignKey("bot.messages.id"), nullable=False
        ),
        sa.Column("started_at", TIME, nullable=False),
        sa.Column("finished_at", TIME),
        sa.Column("outcome", sa.Text),
        sa.Column("error", sa.Text),
        schema="bot",
    )
    op.create_table(
        "settings",
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("value", JSONB, nullable=False),
        sa.Column("updated_at", TIME, nullable=False),
        schema="bot",
    )


def downgrade() -> None:
    for name in TABLES:
        op.drop_table(name, schema="bot")
    op.execute("DROP SCHEMA bot")
