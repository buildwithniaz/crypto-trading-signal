import logging
import sys

from signalbot.logging_setup import RedactingFormatter


def _record(message: str, exc_info=None) -> logging.LogRecord:
    return logging.LogRecord("t", logging.INFO, __file__, 1, message, None, exc_info)


def test_secret_is_redacted_from_message() -> None:
    text = RedactingFormatter(["hunter2"]).format(_record("password=hunter2"))
    assert "hunter2" not in text
    assert "***" in text


def test_secret_is_redacted_from_traceback() -> None:
    try:
        raise RuntimeError("cannot connect with hunter2")
    except RuntimeError:
        record = _record("failed", sys.exc_info())
    assert "hunter2" not in RedactingFormatter(["hunter2"]).format(record)


def test_empty_secret_does_not_change_the_message() -> None:
    assert RedactingFormatter([""]).format(_record("hello")).endswith("hello")
