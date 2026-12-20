"""Validated configuration: TOML for settings, .env for secrets."""

import tomllib
from datetime import date, time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "settings.toml"

ExchangeId = Literal["binanceusdm", "bybit", "okx"]
Timeframe = Literal["15m", "30m", "1h"]
OpenInterestTimeframe = Literal["30m", "1h"]


class _Section(BaseModel):
    # Unknown keys are errors, so a typo (or an API key) cannot slip in unnoticed.
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExchangeConfig(_Section):
    primary: ExchangeId
    fallbacks: list[ExchangeId] = []

    @model_validator(mode="after")
    def _primary_not_in_fallbacks(self) -> "ExchangeConfig":
        if self.primary in self.fallbacks:
            raise ValueError("the primary exchange must not also be a fallback")
        return self


class CollectionConfig(_Section):
    timeframes: list[Timeframe] = Field(min_length=1)
    open_interest_timeframes: list[OpenInterestTimeframe] = Field(min_length=1)
    history_days: int = Field(gt=0)
    close_delay_seconds: int = Field(ge=0)
    refetch_candles: int = Field(ge=1)
    symbol_concurrency: int = Field(ge=1, le=16)
    archive_concurrency: int = Field(ge=1, le=32)
    gap_attempts_before_unavailable: int = Field(ge=2)


class RetryConfig(_Section):
    max_attempts: int = Field(ge=1)
    base_delay_seconds: float = Field(gt=0)
    max_delay_seconds: float = Field(gt=0)
    rate_limit_delay_seconds: float = Field(gt=0)


class FreshnessConfig(_Section):
    candle_max_lag_intervals: int = Field(ge=0)
    candle_grace_seconds: int = Field(ge=0)
    funding_max_age_hours: int = Field(gt=0)
    open_interest_max_lag_intervals: int = Field(ge=1)
    watchlist_max_age_hours: int = Field(gt=0)


class UniverseConfig(_Section):
    size: int = Field(gt=0)
    always_include: list[str]
    min_listing_age_days: int = Field(ge=0)
    volume_lookback_days: int = Field(gt=0)
    refresh_time_utc: time
    excluded_bases: list[str]
    stable_bases: list[str]

    @field_validator("always_include", "excluded_bases", "stable_bases")
    @classmethod
    def _normalise(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(item.strip().upper() for item in value))

    @model_validator(mode="after")
    def _no_contradictions(self) -> "UniverseConfig":
        clash = set(self.always_include) & (set(self.excluded_bases) | set(self.stable_bases))
        if clash:
            raise ValueError(f"always_include contains excluded assets: {sorted(clash)}")
        return self


class ValidFrom(_Section):
    market_id: str
    day: date


class PastWatchlistConfig(_Section):
    confirmed_crypto: list[str]
    same_coin: list[list[str]]
    valid_from: list[ValidFrom]

    @model_validator(mode="after")
    def _no_contradictions(self) -> "PastWatchlistConfig":
        symbols = [symbol for group in self.same_coin for symbol in group]
        if any(len(group) < 2 for group in self.same_coin) or len(set(symbols)) != len(symbols):
            raise ValueError("same_coin groups need two or more symbols, each in only one group")
        ids = [item.market_id for item in self.valid_from]
        if len(set(ids)) != len(ids):
            raise ValueError("valid_from has the same symbol more than once")
        return self


class ExcludedDay(_Section):
    day: date
    reason: str = Field(min_length=1)


class OpenInterestConfig(_Section):
    excluded_days: list[ExcludedDay]


class RegimeConfig(_Section):
    block_alt_longs_in_btc_downtrend: bool


class BacktestConfig(_Section):
    taker_fee: float = Field(ge=0, lt=0.01)
    maker_fee: float = Field(ge=0, lt=0.01)
    # If true, a target pays the maker fee and no slippage, but price must trade
    # past it. Otherwise, it's filled like any other order.
    targets_use_maker: bool
    slippage_base: float = Field(ge=0)
    slippage_atr_share: float = Field(ge=0)
    slippage_impact: float = Field(ge=0)
    # Changes fills only, so tests with higher slippage use the same entry rules.
    slippage_multiplier: float = Field(ge=1)
    max_volume_share: float = Field(gt=0, le=1)
    max_cost_r: float = Field(gt=0)
    starting_equity: float = Field(gt=0)
    risk_per_trade: float = Field(gt=0, le=0.01)
    max_position_equity: float = Field(gt=0)
    min_order_value: float = Field(ge=0)
    max_positions: int = Field(ge=1)
    max_same_direction: int = Field(ge=1)
    max_open_risk: float = Field(gt=0)


class LoggingConfig(_Section):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    file: Path = Path("logs/signalbot.log")
    max_bytes: int = Field(default=10_000_000, gt=0)
    backup_count: int = Field(default=5, ge=0)


class ApprovedSetup(_Section):
    """The user's approval. A setup also needs a passing promotion record."""

    strategy: str = Field(min_length=1)
    variant: str = Field(min_length=1)
    record: str = Field(pattern=r"^[A-Za-z0-9_-]+\.json$")  # in config/promotions


class TelegramConfig(_Section):
    scanning_enabled: bool
    summary_time_utc: time
    summary_max_delay_hours: int = Field(gt=0, lt=24)
    entry_window_minutes: int = Field(gt=0, le=15)
    # A scan that takes longer than this is stopped, and sends nothing.
    scan_timeout_seconds: int = Field(gt=0, lt=300)
    poll_seconds: int = Field(ge=5, le=60)
    price_max_age_seconds: int = Field(ge=60, le=600)
    price_max_difference: float = Field(gt=0, le=0.02)
    # Claude's review, using the user's Pro login. Fixed in docs/live-observation-plan.md.
    review: Literal["off", "claude"]
    review_command: Path
    # Fixed for the whole observation. Changing it would start a new observation.
    review_model: Literal["claude-opus-5-5"]
    review_daily_limit: int = Field(ge=0, le=10)
    review_timeout_seconds: int = Field(gt=0, le=240)
    review_concurrency: int = Field(ge=1, le=2)
    log_file: Path
    # The strategies under live observation. Any strategy not listed isn't scanned.
    strategies: list[Literal["H3", "H3-fast", "T6"]]
    approved: list[ApprovedSetup]


class AppConfig(_Section):
    exchange: ExchangeConfig
    collection: CollectionConfig
    retry: RetryConfig
    freshness: FreshnessConfig
    universe: UniverseConfig
    past_watchlists: PastWatchlistConfig
    open_interest: OpenInterestConfig
    regime: RegimeConfig
    backtest: BacktestConfig
    telegram: TelegramConfig
    logging: LoggingConfig


class DatabaseSettings(BaseSettings):
    """Database credentials from the environment or .env."""

    model_config = SettingsConfigDict(
        env_prefix="POSTGRES_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Not "localhost": Windows tries IPv6 first, but Docker only listens on IPv4.
    host: str = "127.0.0.1"
    port: int = 5432
    db: str = "crypto_signals"
    user: str = "crypto"
    password: SecretStr = Field(min_length=1)

    def url(self, database: str | None = None) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.user,
            password=self.password.get_secret_value(),
            host=self.host,
            port=self.port,
            database=database or self.db,
        )


class ResearchDatabaseSettings(BaseSettings):
    """Login for features, the scanner and backtests. Can't read original OI.

    Deliberately separate from the owner's settings: it never falls back to them.
    """

    model_config = SettingsConfigDict(
        env_prefix="RESEARCH_DB_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 5432
    db: str = "crypto_signals"
    user: str = "signalbot_research"
    password: SecretStr = Field(min_length=1)

    def url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.user,
            password=self.password.get_secret_value(),
            host=self.host,
            port=self.port,
            database=self.db,
        )


class BotDatabaseSettings(BaseSettings):
    """The bot's login. It can write only to its own tables, and can't read OI values."""

    model_config = SettingsConfigDict(
        env_prefix="BOT_DB_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 5432
    db: str = "crypto_signals"
    user: str = "signalbot_bot"
    password: SecretStr = Field(min_length=1)

    def url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.user,
            password=self.password.get_secret_value(),
            host=self.host,
            port=self.port,
            database=self.db,
        )


class TelegramSettings(BaseSettings):
    """The bot's token, and the only person it talks to. All are required."""

    model_config = SettingsConfigDict(
        env_prefix="TELEGRAM_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # Otherwise, an error message could include the token or an ID.
        hide_input_in_errors=True,
    )

    bot_token: SecretStr = Field(min_length=1)
    chat_id: int = Field(gt=0, repr=False)
    admin_user_id: int = Field(gt=0, repr=False)

    @model_validator(mode="after")
    def _private_chat(self) -> "TelegramSettings":
        # Telegram uses the same number for a person and their private chat.
        if self.chat_id != self.admin_user_id:
            raise ValueError("the chat must be the admin's own private chat")
        return self

    def secrets(self) -> list[str]:
        return [self.bot_token.get_secret_value(), str(self.chat_id), str(self.admin_user_id)]


def load_config(path: Path = DEFAULT_CONFIG) -> AppConfig:
    with path.open("rb") as handle:
        return AppConfig.model_validate(tomllib.load(handle))
