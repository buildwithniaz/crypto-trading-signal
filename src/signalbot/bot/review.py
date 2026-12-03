"""Claude's review of each new signal, using the user's Pro login. It never changes a signal.

The answer is saved before the signal is sent, and shown in its message. A veto
only marks the signal. It can't block it, change it or affect the label. Any
failure, including the daily limit, is saved as "no review", and the signal is
still sent. The rules are fixed in docs/live-observation-plan.md.
"""

import asyncio
import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from signalbot.bot.model import Signal
from signalbot.config import PROJECT_ROOT, TelegramConfig

log = logging.getLogger(__name__)

PROMPT_FILE = PROJECT_ROOT / "config" / "review_prompt.txt"
# Removed before running claude, so it can only use the user's Pro login.
API_VARIABLES = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_OAUTH_TOKEN",
)
SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["CONFIRM", "VETO"]},
        "confidence": {"type": "integer", "minimum": 0, "maximum": 100},
        "reason": {"type": "string", "maxLength": 300},
        "sources": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
    },
    "required": ["decision", "confidence", "reason", "sources"],
    "additionalProperties": False,
}
MAX_OUTPUT = 2_000_000


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    decision: Literal["CONFIRM", "VETO"]
    confidence: int = Field(ge=0, le=100)
    reason: str = Field(min_length=1, max_length=300)
    sources: list[str] = Field(max_length=8)


@dataclass(frozen=True)
class Review:
    status: Literal["reviewed", "no review"]
    requested_at: datetime
    finished_at: datetime
    prompt_sha256: str
    decision: Literal["CONFIRM", "VETO"] | None = None
    confidence: int | None = None
    reason: str | None = None
    sources: tuple[str, ...] = ()
    # Why there's no review, whether claude was run, how long it took, etc.
    details: dict[str, Any] = field(default_factory=dict)

    def line(self) -> str:
        """For the Telegram message. One line, so it can't look like another part."""
        if self.status != "reviewed":
            return f"Claude review: none ({self.details.get('why', 'unknown')})"
        reason = " ".join((self.reason or "").split())
        return f"Claude review: {self.decision} ({self.confidence}/100): {reason}"


class Reviewer(Protocol):
    async def review_all(
        self, signals: Sequence[Signal], already_today: int
    ) -> dict[str, Review]:
        """One review per signal, by ID, in the order given. Never raises."""
        ...


def prompt_text(path: Path = PROMPT_FILE) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def signal_data(signal: Signal) -> str:
    """Only facts about the signal, as JSON data, never as instructions."""
    plan = signal.plan
    return json.dumps(
        {
            "coin": signal.subject,
            "direction": "long" if plan.get("direction") == 1 else "short",
            "strategy": signal.setup.strategy,
            "timeframe": signal.timeframe,
            "signal_time_utc": signal.decision_time.isoformat(),
            "price": plan.get("price"),
            "stop": plan.get("stop"),
        },
        sort_keys=True,
    )


class NoReview:
    """For when reviews are off."""

    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now

    async def review_all(
        self, signals: Sequence[Signal], already_today: int
    ) -> dict[str, Review]:
        now = self._now()
        return {
            signal.id: Review("no review", now, now, "", details={"why": "reviews are off"})
            for signal in signals
        }


# Runs a command: (command, stdin, environment, folder, timeout) -> (exit code, output).
Runner = Callable[
    [Sequence[str], bytes, Mapping[str, str], Path, float], Awaitable[tuple[int, bytes]]
]


class ReviewTimeout(Exception):
    pass


async def run_command(
    command: Sequence[str], stdin: bytes, env: Mapping[str, str], folder: Path, timeout: float
) -> tuple[int, bytes]:
    """The process is always stopped before this returns."""
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=folder,
        env=dict(env),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(stdin), timeout)
    except TimeoutError as error:
        raise ReviewTimeout from error
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    return process.returncode or 0, output[:MAX_OUTPUT]


def clean_environment(source: Mapping[str, str] = os.environ) -> dict[str, str]:
    return {key: value for key, value in source.items() if key.upper() not in API_VARIABLES}


class ClaudeReviewer:
    def __init__(
        self,
        config: TelegramConfig,
        *,
        runner: Runner = run_command,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        prompt: str | None = None,
    ) -> None:
        self._exe = str(config.review_command.expanduser())
        self._model = config.review_model
        self._limit = config.review_daily_limit
        self._timeout = config.review_timeout_seconds
        self._semaphore = asyncio.Semaphore(config.review_concurrency)
        self._runner = runner
        self._now = now
        self._prompt = prompt if prompt is not None else prompt_text()
        self._hash = prompt_hash(self._prompt)

    def command(self) -> list[str]:
        return [
            self._exe,
            "-p",
            "--output-format", "stream-json",
            "--verbose",
            "--model", self._model,
            "--json-schema", json.dumps(SCHEMA, separators=(",", ":")),
            "--tools", "WebSearch,WebFetch",
            "--allowedTools", "WebSearch", "WebFetch",
            "--permission-mode", "dontAsk",
            "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}',
            "--setting-sources", "",
            "--no-session-persistence",
        ]  # fmt: skip

    async def review_all(
        self, signals: Sequence[Signal], already_today: int
    ) -> dict[str, Review]:
        """The first signals in the list get the remaining reviews for today."""
        left = max(0, self._limit - already_today)
        chosen, extra = signals[:left], signals[left:]
        found = {signal.id: self._skipped("daily limit") for signal in extra}
        if chosen:
            login = await self._login()
            if login is not None:
                return found | {signal.id: self._skipped(login) for signal in chosen}
        results = await asyncio.gather(*(self._review(signal) for signal in chosen))
        return {signal.id: review for signal, review in zip(chosen, results, strict=True)} | found

    def _skipped(self, why: str, **details: Any) -> Review:
        now = self._now()
        return Review("no review", now, now, self._hash, details={"why": why, **details})

    async def _login(self) -> str | None:
        """Why claude can't be used now, or None if it's signed in with a subscription."""
        command = [self._exe, "auth", "status", "--json"]
        try:
            code, output = await self._runner(
                command, b"", clean_environment(), Path(tempfile.gettempdir()), 30
            )
            status = json.loads(output)
        except Exception as error:
            return f"login check failed ({type(error).__name__})"
        if not isinstance(status, dict):
            return "login check failed (unexpected answer)"
        if code != 0 or not status.get("loggedIn"):
            return "claude isn't signed in"
        method = str(status.get("authMethod", "")).lower()
        if method in ("", "none") or "key" in method or status.get("apiProvider") != "firstParty":
            return f"claude isn't using a Pro login ({method or 'unknown'})"
        return None

    async def _review(self, signal: Signal) -> Review:
        async with self._semaphore:
            started = self._now()
            stdin = (self._prompt + signal_data(signal) + "\n").encode()
            try:
                with tempfile.TemporaryDirectory(prefix="signalbot-review-") as folder:
                    code, output = await self._runner(
                        self.command(), stdin, clean_environment(), Path(folder), self._timeout
                    )
            except ReviewTimeout:
                return self._failed(started, "timeout")
            except Exception as error:
                return self._failed(started, f"error ({type(error).__name__})")
            details = {"called": True, "output_sha256": hashlib.sha256(output).hexdigest()}
            try:
                answer, info = parse_output(output, self._model)
            except (ValueError, ValidationError) as error:
                why = "invalid answer" if code == 0 else f"exit code {code}"
                log.warning("%s: review failed: %s", signal.id, type(error).__name__)
                return self._failed(started, why, **details)
            return Review(
                "reviewed",
                started,
                self._now(),
                self._hash,
                answer.decision,
                answer.confidence,
                answer.reason,
                tuple(answer.sources),
                details | info,
            )

    def _failed(self, started: datetime, why: str, **details: Any) -> Review:
        return Review(
            "no review", started, self._now(), self._hash,
            details={"why": why, "called": True, **details},
        )


def parse_output(output: bytes, model: str | None = None) -> tuple[Answer, dict[str, Any]]:
    """The answer from claude's stream-json output, and safe details about the run.

    The run must say it isn't using an API key, and must end in success.
    """
    lines = [json.loads(line) for line in output.decode("utf-8", "replace").splitlines() if line.strip()]
    init = next((item for item in lines if item.get("type") == "system" and item.get("subtype") == "init"), None)
    result = next((item for item in reversed(lines) if item.get("type") == "result"), None)
    if init is None or result is None:
        raise ValueError("incomplete output")
    if init.get("apiKeySource", "none") != "none":
        raise ValueError("an API key was used")
    if model is not None and init.get("model") != model:
        raise ValueError("another model answered")
    if result.get("is_error") or result.get("subtype") != "success":
        raise ValueError("the run failed")
    structured = result.get("structured_output")
    if structured is None:
        structured = json.loads(result.get("result") or "null")
    answer = Answer.model_validate(structured)
    info = {
        "model": init.get("model"),
        "duration_ms": result.get("duration_ms"),
        "turns": result.get("num_turns"),
    }
    return answer, info


def make_reviewer(config: TelegramConfig, now: Callable[[], datetime]) -> Reviewer:
    if config.review == "off":
        return NoReview(now)
    return ClaudeReviewer(config, now=now)
