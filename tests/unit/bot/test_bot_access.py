"""The bot only listens to its owner, and never reveals its token or IDs."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from telegram import Chat, Message, Update, User

from signalbot.bot.access import owner_only
from signalbot.config import AppConfig, TelegramSettings, load_config

OWNER, STRANGER, GROUP = 111222333, 999888777, -1001234
TOKEN = "123456:made-up-token"


def settings(**values: object) -> TelegramSettings:
    given = {"bot_token": TOKEN, "chat_id": OWNER, "admin_user_id": OWNER} | values
    return TelegramSettings(_env_file=None, **given)


def update(user: int, chat: int, kind: str = Chat.PRIVATE, field: str = "message") -> Update:
    message = Message(
        message_id=1,
        date=datetime(2026, 12, 1, tzinfo=UTC),
        chat=Chat(id=chat, type=kind),
        from_user=User(id=user, first_name="Test", is_bot=False),
        text="/pause",
    )
    return Update(update_id=1, **{field: message})


def test_the_owner_is_accepted() -> None:
    assert owner_only(settings()).check_update(update(OWNER, OWNER))


@pytest.mark.parametrize(
    "other",
    [
        update(STRANGER, STRANGER),
        update(STRANGER, OWNER),
        update(OWNER, STRANGER),
        update(OWNER, GROUP, Chat.SUPERGROUP),
        update(OWNER, OWNER, Chat.GROUP),
        update(OWNER, OWNER, field="edited_message"),
        update(OWNER, OWNER, field="channel_post"),
    ],
    ids=["stranger", "wrong user", "wrong chat", "group", "wrong type", "edit", "channel"],
)
def test_everything_else_is_ignored(other: Update) -> None:
    assert not owner_only(settings()).check_update(other)


@pytest.mark.parametrize("name", ["bot_token", "chat_id", "admin_user_id"])
def test_every_setting_is_required(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("BOT_TOKEN", "CHAT_ID", "ADMIN_USER_ID"):
        monkeypatch.delenv(f"TELEGRAM_{key}", raising=False)
    values = {"bot_token": TOKEN, "chat_id": OWNER, "admin_user_id": OWNER}
    del values[name]
    with pytest.raises(ValidationError):
        TelegramSettings(_env_file=None, **values)
    with pytest.raises(ValidationError):
        TelegramSettings(_env_file=None, **values, **{name: ""})


@pytest.mark.parametrize("values", [{"chat_id": GROUP}, {"chat_id": STRANGER}])
def test_only_the_owners_private_chat_is_allowed(values: dict[str, int]) -> None:
    with pytest.raises(ValidationError) as caught:
        settings(**values)
    for hidden in (TOKEN, str(OWNER), str(abs(values["chat_id"]))):
        assert hidden not in str(caught.value)


def test_the_token_and_ids_are_hidden_when_printed() -> None:
    text = repr(settings()) + str(settings())
    assert TOKEN not in text
    assert str(OWNER) not in text
    assert set(settings().secrets()) == {TOKEN, str(OWNER)}


def test_observation_is_on_and_nothing_is_approved() -> None:
    """Turned on by the user on 4 December 2026. The label still can't come off."""
    telegram = load_config().telegram
    assert telegram.scanning_enabled is True
    assert telegram.review == "claude"
    assert telegram.strategies == ["H3", "H3-fast", "T6"]
    assert telegram.approved == []


def test_review_settings_are_as_pre_registered() -> None:
    telegram = load_config().telegram
    assert telegram.review_daily_limit == 10
    assert telegram.review_timeout_seconds == 240
    assert telegram.review_concurrency == 2
    assert telegram.review_command.name == "claude.exe"
    assert telegram.review_model == "claude-opus-5-5"
    raw = load_config().model_dump()
    for name, value in (("review", "api"), ("review_daily_limit", 11),
                        ("review_timeout_seconds", 241), ("review_concurrency", 3),
                        ("review_model", "claude-sonnet-5-5")):
        changed = {**raw, "telegram": {**raw["telegram"], name: value}}
        with pytest.raises(ValidationError):
            AppConfig.model_validate(changed)


def test_a_record_must_be_a_file_in_the_promotions_folder() -> None:
    raw = load_config().model_dump()
    for record in ("../x.json", r"C:\x.json", "a/b.json", "x.txt"):
        raw["telegram"]["approved"] = [{"strategy": "A", "variant": "B", "record": record}]
        with pytest.raises(ValidationError):
            AppConfig.model_validate(raw)
