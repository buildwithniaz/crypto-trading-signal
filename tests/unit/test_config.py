import tomllib
from datetime import date

import pytest
from pydantic import ValidationError

from signalbot.config import DEFAULT_CONFIG, AppConfig, DatabaseSettings, load_config


@pytest.fixture
def raw() -> dict:
    return tomllib.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))


def test_shipped_config_matches_the_approved_plan() -> None:
    config = load_config()
    assert config.exchange.primary == "binanceusdm"
    assert config.collection.timeframes == ["15m", "30m", "1h"]
    assert config.collection.open_interest_timeframes == ["30m", "1h"]
    assert config.collection.history_days == 730
    assert config.universe.always_include == ["TAO", "SOL", "LINK", "SUI"]
    assert "SILVER" in config.universe.excluded_bases
    assert date(2026, 10, 15) in [item.day for item in config.open_interest.excluded_days]


def test_4h_is_rejected_because_it_is_built_from_1h(raw: dict) -> None:
    raw["collection"]["timeframes"].append("4h")
    with pytest.raises(ValidationError):
        AppConfig.model_validate(raw)


@pytest.mark.parametrize("key", ["apiKey", "secret", "password"])
def test_exchange_credentials_are_rejected(raw: dict, key: str) -> None:
    raw["exchange"][key] = "x"
    with pytest.raises(ValidationError):
        AppConfig.model_validate(raw)


def test_always_include_cannot_override_an_exclusion(raw: dict) -> None:
    raw["universe"]["always_include"].append("silver")
    with pytest.raises(ValidationError, match="SILVER"):
        AppConfig.model_validate(raw)


def test_blank_database_password_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "")
    with pytest.raises(ValidationError):
        DatabaseSettings(_env_file=None)


def test_database_password_is_hidden_when_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss/word")
    settings = DatabaseSettings(_env_file=None)
    assert "p@ss/word" not in repr(settings)
    assert "p@ss/word" not in str(settings.url())
    assert settings.url().password == "p@ss/word"
