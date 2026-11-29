"""Store where each series' expected history starts.

Without this, "730 days ago" moves every day and gap checks keep changing range.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE series_coverage (
            dataset text NOT NULL,
            exchange text NOT NULL,
            symbol text NOT NULL,
            timeframe text NOT NULL,
            source text NOT NULL,
            start timestamptz NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (dataset, exchange, symbol, timeframe, source)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE series_coverage")
