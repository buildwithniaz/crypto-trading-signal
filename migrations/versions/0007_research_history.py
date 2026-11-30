"""Final watchlists, and the 15m candles and funding for their coins.

Only for dates before the holdout. The database rejects anything later, so a
mistake in the import can't add holdout data. Step 10 must not loosen this
before the user approves opening the holdout.

It also rejects PUMPUSDT data from before 10 July 2025. Until then, the symbol
was used for another contract.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TABLES = (
    """
    CREATE TABLE research.past_watchlists (
        month date NOT NULL CHECK (extract(day FROM month) = 1),
        market_id text NOT NULL,
        rank integer NOT NULL CHECK (rank >= 1),
        median_daily_volume numeric NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (month, market_id),
        UNIQUE (month, rank),
        CONSTRAINT before_holdout CHECK (month < DATE '2026-09-01')
    )
    """,
    # Candle OPEN time. The last one allowed closes exactly when the holdout starts.
    """
    CREATE TABLE research.candles_15m (
        market_id text NOT NULL,
        "timestamp" timestamptz NOT NULL,
        open numeric NOT NULL,
        high numeric NOT NULL,
        low numeric NOT NULL,
        close numeric NOT NULL,
        volume numeric NOT NULL,
        source_path text NOT NULL REFERENCES research.archive_files (path),
        PRIMARY KEY (market_id, "timestamp"),
        CONSTRAINT before_holdout CHECK ("timestamp" < '2026-09-01 00:00:00+00'),
        CONSTRAINT pump_contract CHECK (
            market_id <> 'PUMPUSDT' OR "timestamp" >= '2025-07-10 00:00:00+00'
        )
    )
    """,
    """
    CREATE TABLE research.funding_rates (
        market_id text NOT NULL,
        "timestamp" timestamptz NOT NULL,
        rate numeric NOT NULL,
        source_path text NOT NULL REFERENCES research.archive_files (path),
        PRIMARY KEY (market_id, "timestamp"),
        CONSTRAINT before_holdout CHECK ("timestamp" < '2026-09-01 00:00:00+00'),
        CONSTRAINT pump_contract CHECK (
            market_id <> 'PUMPUSDT' OR "timestamp" >= '2025-07-10 00:00:00+00'
        )
    )
    """,
    # At least one settlement is missing between these times. Gaps are never filled.
    """
    CREATE TABLE research.funding_gaps (
        market_id text NOT NULL,
        start timestamptz NOT NULL,
        "end" timestamptz NOT NULL,
        PRIMARY KEY (market_id, start),
        CONSTRAINT before_holdout CHECK ("end" < '2026-09-01 00:00:00+00')
    )
    """,
)


def upgrade() -> None:
    for statement in TABLES:
        op.execute(statement)


def downgrade() -> None:
    for name in ("funding_gaps", "funding_rates", "candles_15m", "past_watchlists"):
        op.execute(f"DROP TABLE research.{name}")
