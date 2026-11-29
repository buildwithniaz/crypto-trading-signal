"""Read the latest saved watchlist. Only for the live scanner, never for backtests.

It was chosen using recent volume, so using it in a backtest would be hindsight.
"""

from datetime import datetime

from sqlalchemy import Engine, text

from signalbot.marketdata.scope import DataScope


def load_live_watchlist(
    engine: Engine, exchange: str, scope: DataScope
) -> tuple[datetime, list[str]] | None:
    """When the latest watchlist was made, and its coins. None if there isn't one."""
    if scope.purpose != "live":
        raise ValueError("the latest watchlist can't be used for backtests")
    query = text(
        """
        SELECT s.as_of, m.symbol
        FROM public.universe_members m
        JOIN public.universe_snapshots s ON s.id = m.snapshot_id
        WHERE s.id = (
            SELECT id FROM public.universe_snapshots
            WHERE exchange = :exchange AND as_of <= :end
            ORDER BY as_of DESC, id DESC LIMIT 1
        )
        ORDER BY m.rank NULLS LAST, m.symbol
        """
    )
    with engine.connect() as connection:
        rows = connection.execute(query, {"exchange": exchange, "end": scope.end}).all()
    if not rows:
        return None
    return rows[0].as_of, [row.symbol for row in rows]
