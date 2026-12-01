"""Made-up signals, a fake Telegram server and an in-memory database.

Nothing here uses the network, the real database or `.env`.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool
from telegram import Bot
from telegram.request import BaseRequest, RequestData

from signalbot.bot.labels import LabelGate
from signalbot.bot.model import DataPoint, Signal
from signalbot.bot.promotion import Setup
from signalbot.bot.store import Store, metadata
from signalbot.config import load_config

T0 = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
OWNER = 111222333
TOKEN = "123456:made-up-token"
COIN = "SOL/USDT:USDT"
SETUP = Setup("B-1h", "immediate-1.5R", "single")

# A response is (HTTP status, JSON), or an error to raise.
Response = tuple[int, dict[str, Any]] | BaseException


def make_store() -> Store:
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def attach(connection: Any, _: Any) -> None:
        connection.execute("ATTACH DATABASE ':memory:' AS bot")

    metadata.create_all(engine)
    return Store(engine)


class Clock:
    """Time only moves when a test moves it, or when the code sleeps."""

    def __init__(self, now: datetime = T0) -> None:
        self.time = now
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return self.time

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.time += timedelta(seconds=seconds)


class FakeTelegram(BaseRequest):
    """Replaces only the network, so the library's own error handling is tested."""

    def __init__(self, *responses: Response) -> None:
        super().__init__()
        self.responses = list(responses)
        self.sent: list[dict[str, Any]] = []
        self.before_reply: Callable[[], None] | None = None

    @property
    def read_timeout(self) -> float:
        return 1.0

    async def initialize(self) -> None: ...

    async def shutdown(self) -> None: ...

    async def do_request(
        self,
        url: str,
        method: str,
        request_data: RequestData | None = None,
        *_: Any,
        **__: Any,
    ) -> tuple[int, bytes]:
        assert urlsplit(url).path.endswith("/sendMessage"), "unexpected Telegram call"
        assert request_data is not None
        self.sent.append(request_data.parameters)
        if self.before_reply:
            self.before_reply()
        response = self.responses.pop(0) if self.responses else ok(len(self.sent))
        if isinstance(response, BaseException):
            raise response
        status, body = response
        return status, json.dumps(body).encode()

    def bot(self) -> Bot:
        return Bot(TOKEN, request=self, get_updates_request=self)


def ok(message_id: int) -> Response:
    chat = {"id": OWNER, "type": "private", "first_name": "Test"}
    result = {"message_id": message_id, "date": 1_800_000_000, "chat": chat, "text": "x"}
    return 200, {"ok": True, "result": result}


def error(status: int, description: str = "made up", **parameters: Any) -> Response:
    body: dict[str, Any] = {"ok": False, "error_code": status, "description": description}
    if parameters:
        body["parameters"] = parameters
    return status, body


def make_gate() -> LabelGate:
    """Uses the real config, where nothing is approved."""
    return LabelGate(load_config())


def make_signal(**changes: Any) -> Signal:
    values: dict[str, Any] = {
        "id": "T-20261210-1400-SOL-B1H",
        "setup": SETUP,
        "timeframe": "1h",
        "subject": COIN,
        "decision_time": T0,
        "valid_until": T0 + 15 * MINUTE,
        "labelled": True,
        "regime": "RANGE",
        "result": "REJECTED (-0.096R)",
        "evidence": ("1h range breakout",),
        "data": (DataPoint("candles", T0, "binanceusdm:rest"),),
        "plan": {},
    }
    return Signal(**(values | changes))
