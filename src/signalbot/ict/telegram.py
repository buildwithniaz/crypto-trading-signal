"""Plain-text Telegram delivery to the owner's chat. A message that may have arrived is never resent."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import httpx

from signalbot.ict.store import Store

log = logging.getLogger(__name__)
CAPTION_MAX = 1024
TEXT_MAX = 4096


class Transport:
    def __init__(self, token: str, chat_id: str) -> None:
        self._base = f"https://api.telegram.org/bot{token}/"
        self._chat = chat_id
        self._http = httpx.Client(timeout=30)

    def send(self, text: str, photo: str | None, reply_to: int | None) -> int:
        data: dict = {"chat_id": self._chat}
        if reply_to:
            data["reply_parameters"] = f'{{"message_id": {reply_to}, "allow_sending_without_reply": true}}'
        if photo:
            data["caption"] = text[:CAPTION_MAX]
            with open(photo, "rb") as fh:
                r = self._http.post(self._base + "sendPhoto", data=data, files={"photo": fh})
        else:
            data["text"] = text[:TEXT_MAX]
            data["link_preview_options"] = '{"is_disabled": true}'
            r = self._http.post(self._base + "sendMessage", data=data)
        body = r.json()
        if not body.get("ok"):
            raise Rejected(f"{r.status_code} {body.get('description', '')[:120]}")
        return int(body["result"]["message_id"])


class Rejected(Exception):
    """Telegram answered and refused: it wasn't delivered and a retry won't help."""


def from_env() -> Transport | None:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log.error("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID missing from .env: messages stay queued")
        return None
    return Transport(token, chat)


def flush(store: Store, transport: Transport | None) -> int:
    """Send queued messages in order. Stops at the first that can't go yet."""
    if transport is None:
        return 0
    sent = 0
    for m in store.queued():
        photo = m["photo"] if m["photo"] and Path(m["photo"]).exists() else None
        store.set_message(m["key"], "sending")
        try:
            tid = transport.send(m["text"], photo, store.telegram_id(m["reply_key"]))
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            store.set_message(m["key"], "queued", error=type(error).__name__)  # never left: safe to retry
            log.warning("telegram not reachable (%s); will retry", type(error).__name__)
            return sent
        except Rejected as error:
            store.set_message(m["key"], "failed", error=str(error))
            log.error("telegram refused %s: %s", m["key"], error)
            continue
        except Exception as error:  # noqa: BLE001 - may have been delivered
            store.set_message(m["key"], "unconfirmed", error=type(error).__name__)
            log.warning("message %s unconfirmed (%s); not resending", m["key"], type(error).__name__)
            continue
        store.set_message(m["key"], "sent", telegram_id=tid)
        sent += 1
    return sent
