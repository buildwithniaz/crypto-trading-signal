"""Store each coin and day's archive open interest time-shift result."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE oi_shift_checks (
            exchange text NOT NULL,
            symbol text NOT NULL,
            day date NOT NULL,
            result text NOT NULL CHECK (result IN ('0', '5m', 'unclear')),
            reason text NOT NULL,
            readings integer NOT NULL,
            error_bp numeric,
            separation numeric,
            checked_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (exchange, symbol, day)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE oi_shift_checks")
