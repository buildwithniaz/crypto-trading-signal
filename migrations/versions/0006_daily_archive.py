"""Daily archive candles, used only to rebuild past watchlists.

Kept apart from the collector's tables. Each archive symbol is its own series:
XUSDT and XUSDTSETTLED can be different contracts, so they're never merged.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE research.archive_files (
            path text PRIMARY KEY,
            market_id text NOT NULL,
            timeframe text NOT NULL,
            sha256 text NOT NULL,
            bytes integer NOT NULL,
            candles integer NOT NULL,
            downloaded_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE research.daily_candles (
            market_id text NOT NULL,
            day date NOT NULL,
            open numeric NOT NULL,
            high numeric NOT NULL,
            low numeric NOT NULL,
            close numeric NOT NULL,
            volume numeric NOT NULL,
            quote_volume numeric NOT NULL,
            source_path text NOT NULL REFERENCES research.archive_files (path),
            PRIMARY KEY (market_id, day)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE research.daily_candles")
    op.execute("DROP TABLE research.archive_files")
