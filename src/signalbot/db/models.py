"""Database tables. All times are UTC; market values are exact NUMERICs."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        Decimal: Numeric,
        str: Text,
        dict[str, Any]: JSONB,
    }


class StoredMixin:
    """Where a row came from, when we first saved it, and when it last changed."""

    source: Mapped[str]
    ingested_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Instrument(Base):
    __tablename__ = "instruments"

    exchange: Mapped[str] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(primary_key=True)
    market_id: Mapped[str]
    base: Mapped[str]
    quote: Mapped[str]
    settle: Mapped[str]
    contract_type: Mapped[str | None]
    underlying_type: Mapped[str | None]
    contract_size: Mapped[Decimal | None]
    listed_at: Mapped[datetime | None]
    active: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Candle(StoredMixin, Base):
    __tablename__ = "candles"

    exchange: Mapped[str] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(primary_key=True)
    timeframe: Mapped[str] = mapped_column(primary_key=True)
    # Candle OPEN time. The candle is only known from close_time onwards.
    timestamp: Mapped[datetime] = mapped_column(primary_key=True)
    close_time: Mapped[datetime]
    open: Mapped[Decimal]
    high: Mapped[Decimal]
    low: Mapped[Decimal]
    close: Mapped[Decimal]
    volume: Mapped[Decimal]


class FundingRate(StoredMixin, Base):
    __tablename__ = "funding_rates"

    exchange: Mapped[str] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(primary_key=True)
    rate: Mapped[Decimal]


class OpenInterest(StoredMixin, Base):
    __tablename__ = "open_interest"

    exchange: Mapped[str] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(primary_key=True)
    timeframe: Mapped[str] = mapped_column(primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(primary_key=True)
    # Part of the key: archive and API readings are never merged.
    source: Mapped[str] = mapped_column(primary_key=True)
    amount: Mapped[Decimal | None]  # in the base asset
    value: Mapped[Decimal | None]  # in the quote asset


class UniverseSnapshot(Base):
    __tablename__ = "universe_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    exchange: Mapped[str]
    as_of: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Selection rules used, plus any always-included assets that were missing.
    details: Mapped[dict[str, Any]]


class UniverseMember(Base):
    __tablename__ = "universe_members"

    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("universe_snapshots.id", ondelete="CASCADE"), primary_key=True
    )
    symbol: Mapped[str] = mapped_column(primary_key=True)
    rank: Mapped[int | None]  # empty if added only by always_include
    median_daily_volume: Mapped[Decimal | None]
    reason: Mapped[str]


class CollectionRun(Base):
    __tablename__ = "collection_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    command: Mapped[str]
    exchange: Mapped[str]
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
    status: Mapped[str]  # running, ok, partial or failed
    stats: Mapped[dict[str, Any]]


class DataGap(Base):
    __tablename__ = "data_gaps"

    dataset: Mapped[str] = mapped_column(primary_key=True)
    exchange: Mapped[str] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(primary_key=True)
    timeframe: Mapped[str] = mapped_column(primary_key=True)  # "" for funding
    source: Mapped[str] = mapped_column(primary_key=True)  # "" unless OI
    start: Mapped[datetime] = mapped_column(primary_key=True)  # first missing
    end: Mapped[datetime]  # last missing, inclusive
    missing: Mapped[int]
    status: Mapped[str]  # open, repaired, unavailable or review
    attempts: Mapped[int]
    last_attempt_run: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SeriesCoverage(Base):
    """Where a series' expected history starts. Only ever moves earlier."""

    __tablename__ = "series_coverage"

    dataset: Mapped[str] = mapped_column(primary_key=True)
    exchange: Mapped[str] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(primary_key=True)
    timeframe: Mapped[str] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(primary_key=True)
    start: Mapped[datetime]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class OpenInterestExcludedDay(Base):
    """Never used for verified open interest, for any coin. Rows are never removed."""

    __tablename__ = "oi_excluded_days"

    exchange: Mapped[str] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    reason: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class OpenInterestShiftCheck(Base):
    """How far an archive day's labels were from the real reading times."""

    __tablename__ = "oi_shift_checks"

    exchange: Mapped[str] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    result: Mapped[str]  # "0", "5m" or "unclear"; unclear days are never used
    reason: Mapped[str]
    readings: Mapped[int]
    error_bp: Mapped[Decimal | None]
    separation: Mapped[Decimal | None]
    checked_at: Mapped[datetime] = mapped_column(server_default=func.now())
