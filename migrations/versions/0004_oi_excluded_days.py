"""Days that are permanently excluded from verified open interest, for all coins.

Kept separately from each coin's results. Otherwise, rechecking one coin could
bring a bad day back, because the other coins' readings would already be gone.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE oi_excluded_days (
            exchange text NOT NULL,
            day date NOT NULL,
            reason text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (exchange, day)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE oi_excluded_days")
