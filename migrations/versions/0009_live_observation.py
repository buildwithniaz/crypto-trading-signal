"""Live observation: Claude's reviews, scans (including missed ones) and uptime.

Also links each signal to the message its updates reply to, such as a T6
rebalance. Reviews and scans can only be added, never changed, so they show
what was known before each outcome.

Downgrading deletes these records, so back up the database first.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

TIME = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("signals", sa.Column("message_key", sa.Text), schema="bot")
    op.create_table(
        "reviews",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "signal_id", sa.Text, sa.ForeignKey("bot.signals.id"), nullable=False, unique=True
        ),
        sa.Column("requested_at", TIME, nullable=False),
        sa.Column("finished_at", TIME, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("decision", sa.Text),
        sa.Column("confidence", sa.Integer),
        sa.Column("reason", sa.Text),
        sa.Column("sources", JSONB, nullable=False),
        sa.Column("prompt_sha256", sa.Text, nullable=False),
        sa.Column("details", JSONB, nullable=False),
        schema="bot",
    )
    op.create_table(
        "scan_runs",
        sa.Column("slot", TIME, primary_key=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("detail", sa.Text, nullable=False),
        sa.Column("recorded_at", TIME, nullable=False),
        schema="bot",
    )
    op.create_table(
        "uptime",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("started_at", TIME, nullable=False),
        sa.Column("last_seen", TIME, nullable=False),
        schema="bot",
    )


def downgrade() -> None:
    for name in ("uptime", "scan_runs", "reviews"):
        op.drop_table(name, schema="bot")
    op.drop_column("signals", "message_key", schema="bot")
