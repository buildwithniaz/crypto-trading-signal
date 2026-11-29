"""A filtered view: the only open interest the research user can read.

It leaves out the original archive, excluded days and unclear days. It can't
enforce the 15-minute lag, because it doesn't know the decision time. The
reader in marketdata/oi.py does that.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA research")
    op.execute(
        """
        CREATE VIEW research.usable_open_interest AS
        SELECT o.exchange, o.symbol, o."timestamp", o.source, o.amount, o.value
        FROM public.open_interest o
        WHERE o.timeframe = '30m'
          AND (
            o.source = o.exchange || '\\:rest'
            OR (
              o.source = 'binance-vision:metrics-verified'
              AND EXISTS (
                SELECT FROM public.oi_shift_checks c
                WHERE c.exchange = o.exchange
                  AND c.symbol = o.symbol
                  AND c.day = (o."timestamp" AT TIME ZONE 'UTC')::date
                  AND c.result IN ('0', '5m')
              )
            )
          )
          -- Both sources: an unclear day isn't used, even if the API has it.
          AND NOT EXISTS (
            SELECT FROM public.oi_shift_checks c
            WHERE c.exchange = o.exchange
              AND c.symbol = o.symbol
              AND c.day = (o."timestamp" AT TIME ZONE 'UTC')::date
              AND c.result NOT IN ('0', '5m')
          )
          -- Up to and including the next 00:00, which may come from the bad day.
          AND NOT EXISTS (
            SELECT FROM public.oi_excluded_days d
            WHERE d.exchange = o.exchange
              AND o."timestamp" >= d.day::timestamp AT TIME ZONE 'UTC'
              AND o."timestamp" <= (d.day + 1)::timestamp AT TIME ZONE 'UTC'
          )
        """
    )


def downgrade() -> None:
    op.execute("DROP VIEW research.usable_open_interest")
    op.execute("DROP SCHEMA research")
