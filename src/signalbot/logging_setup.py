"""Console and rotating-file logging, with secrets redacted."""

import logging
import time
from collections.abc import Iterable
from logging.handlers import RotatingFileHandler

from signalbot.config import PROJECT_ROOT, LoggingConfig

FORMAT = "%(asctime)sZ %(levelname)s %(name)s %(message)s"


class RedactingFormatter(logging.Formatter):
    """Formats in UTC and replaces known secrets, including in tracebacks."""

    converter = time.gmtime

    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__(FORMAT, datefmt="%Y-%m-%dT%H:%M:%S")
        self._secrets = [secret for secret in secrets if secret]

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text


def setup_logging(
    config: LoggingConfig, secrets: Iterable[str] = (), *, to_file: bool = True
) -> None:
    formatter = RedactingFormatter(secrets)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if to_file:
        path = config.file if config.file.is_absolute() else PROJECT_ROOT / config.file
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                path,
                maxBytes=config.max_bytes,
                backupCount=config.backup_count,
                encoding="utf-8",
            )
        )
    for handler in handlers:
        handler.setFormatter(formatter)
    logging.basicConfig(level=config.level, handlers=handlers, force=True)
    # These log every request, which hides our own messages.
    for noisy in ("ccxt", "httpx", "httpcore", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
