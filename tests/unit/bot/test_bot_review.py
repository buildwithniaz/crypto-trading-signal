"""Claude's review, with `claude` replaced by a stand-in. No prompt is ever sent."""

import asyncio
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from bot_helpers import T0, Clock, make_signal

from signalbot.bot.review import (
    API_VARIABLES,
    PROMPT_FILE,
    ClaudeReviewer,
    ReviewTimeout,
    clean_environment,
    prompt_hash,
    prompt_text,
    run_command,
)
from signalbot.config import load_config

CONFIG = load_config().telegram
SIGNED_IN = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}


def stream(
    answer: Any = None, *, key: str = "none", ok: bool = True, raw: str | None = None,
    model: str = "claude-opus-5-5",
) -> bytes:
    """What `claude -p --output-format stream-json --verbose` prints."""
    answer = answer or {
        "decision": "CONFIRM", "confidence": 70, "reason": "Nothing found.", "sources": ["a"],
    }
    lines = [
        {"type": "system", "subtype": "init", "apiKeySource": key, "model": model},
        {"type": "assistant", "message": {"content": "thinking"}},
        {
            "type": "result",
            "subtype": "success" if ok else "error_max_turns",
            "is_error": not ok,
            "duration_ms": 1234,
            "num_turns": 3,
            "result": raw if raw is not None else "",
            **({"structured_output": answer} if raw is None else {}),
        },
    ]
    return "\n".join(json.dumps(line) for line in lines).encode()


class FakeClaude:
    def __init__(
        self, review: bytes | Exception | None = None, status: Any = SIGNED_IN, delay: float = 0
    ) -> None:
        self.review = stream() if review is None else review
        self.status = status
        self.delay = delay
        self.calls: list[dict[str, Any]] = []
        self.running = 0
        self.most = 0

    async def __call__(
        self, command: Sequence[str], stdin: bytes, env: Mapping[str, str], folder: Path, timeout: float
    ) -> tuple[int, bytes]:
        self.calls.append({"command": list(command), "stdin": stdin, "env": dict(env), "folder": folder, "timeout": timeout})
        if list(command[1:]) == ["auth", "status", "--json"]:
            return 0, json.dumps(self.status).encode()
        self.running += 1
        self.most = max(self.most, self.running)
        try:
            await asyncio.sleep(self.delay)
            if isinstance(self.review, Exception):
                raise self.review
            return 0, self.review
        finally:
            self.running -= 1

    @property
    def reviews(self) -> list[dict[str, Any]]:
        return [call for call in self.calls if "-p" in call["command"]]


def reviewer(fake: FakeClaude) -> ClaudeReviewer:
    return ClaudeReviewer(CONFIG, runner=fake, now=Clock().now)


def signals(count: int) -> list:
    return [make_signal(id=f"T-{n}", plan={"direction": 1, "price": 100.0, "stop": 90.0}) for n in range(count)]


# --- the command ------------------------------------------------------------------


def test_the_command_can_only_search_the_web() -> None:
    command = reviewer(FakeClaude()).command()
    assert command[0].endswith("claude.exe") and "~" not in command[0]
    assert "--bare" not in command
    assert command[command.index("--tools") + 1] == "WebSearch,WebFetch"
    allowed = command.index("--allowedTools")
    assert command[allowed + 1 : allowed + 3] == ["WebSearch", "WebFetch"]
    assert command[command.index("--permission-mode") + 1] == "dontAsk"
    assert command[command.index("--setting-sources") + 1] == ""
    assert command[command.index("--mcp-config") + 1] == '{"mcpServers":{}}'
    assert command[command.index("--model") + 1] == "claude-opus-5-5"
    for flag in ("-p", "--strict-mcp-config", "--no-session-persistence", "--verbose"):
        assert flag in command
    assert command[command.index("--output-format") + 1] == "stream-json"
    schema = json.loads(command[command.index("--json-schema") + 1])
    assert set(schema["required"]) == {"decision", "confidence", "reason", "sources"}
    assert schema["additionalProperties"] is False


def test_api_keys_are_removed_so_only_the_pro_login_can_be_used() -> None:
    env = {name: "secret" for name in API_VARIABLES} | {"PATH": "x", "anthropic_api_key": "y"}
    assert clean_environment(env) == {"PATH": "x"}


def test_the_prompt_is_the_pre_registered_file() -> None:
    text = prompt_text()
    assert text == PROMPT_FILE.read_bytes().decode().replace("\r\n", "\n")
    assert prompt_hash(text) == "99413744c2da4b91e8129a56a06c60bb5cc59a6731ec6e2b8fba63e8b690840d"
    assert text.rstrip().endswith("SIGNAL:")


async def test_a_review_sends_the_prompt_then_the_signal_as_data() -> None:
    fake = FakeClaude()
    found = await reviewer(fake).review_all(signals(1), 0)
    review = found["T-0"]
    assert review.status == "reviewed"
    assert (review.decision, review.confidence, review.reason) == ("CONFIRM", 70, "Nothing found.")
    assert review.sources == ("a",)
    assert review.prompt_sha256 == prompt_hash(prompt_text())
    assert review.details["model"] == "claude-opus-5-5" and review.details["called"]
    call = fake.reviews[0]
    stdin = call["stdin"].decode()
    assert stdin.startswith(prompt_text())
    data = json.loads(stdin[len(prompt_text()):])
    assert data == {
        "coin": "SOL/USDT:USDT", "direction": "long", "strategy": "B-1h", "timeframe": "1h",
        "signal_time_utc": T0.isoformat(), "price": 100.0, "stop": 90.0,
    }
    assert not any(name in call["env"] for name in API_VARIABLES)
    assert call["timeout"] == 240
    assert call["folder"].name.startswith("signalbot-review-")
    assert "VETO" not in review.line() and review.line().startswith("Claude review: CONFIRM")


# --- the login --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "why"),
    [
        ({"loggedIn": False, "authMethod": "none", "apiProvider": "firstParty"}, "isn't signed in"),
        ({"loggedIn": True, "authMethod": "api_key", "apiProvider": "firstParty"}, "isn't using a Pro login"),
        ({"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "bedrock"}, "isn't using a Pro login"),
        ("not json", "login check failed"),
    ],
)
async def test_no_prompt_is_sent_without_a_pro_login(status: Any, why: str) -> None:
    fake = FakeClaude(status=status)
    found = await reviewer(fake).review_all(signals(2), 0)
    assert fake.reviews == []
    assert {r.status for r in found.values()} == {"no review"}
    assert all(why in r.details["why"] for r in found.values())
    assert not any(r.details.get("called") for r in found.values())


# --- bad answers ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "output",
    [
        stream(key="ANTHROPIC_API_KEY"),
        stream(model="claude-sonnet-5-5"),
        stream(ok=False),
        stream({"decision": "MAYBE", "confidence": 50, "reason": "x", "sources": []}),
        stream({"decision": "VETO", "confidence": 101, "reason": "x", "sources": []}),
        stream({"decision": "VETO", "confidence": "50", "reason": "x", "sources": []}),
        stream({"decision": "VETO", "confidence": 50, "reason": "", "sources": []}),
        stream({"decision": "VETO", "confidence": 50, "reason": "x", "sources": ["a"] * 9}),
        stream({"decision": "VETO", "confidence": 50, "reason": "x", "sources": [], "extra": 1}),
        stream(raw="not json"),
        b"",
        b"not json at all",
    ],
)
async def test_any_bad_answer_means_no_review(output: bytes) -> None:
    found = await reviewer(FakeClaude(output)).review_all(signals(1), 0)
    review = found["T-0"]
    assert review.status == "no review"
    assert review.details["called"] is True
    assert review.decision is None


async def test_an_answer_in_the_result_text_is_also_read() -> None:
    raw = json.dumps({"decision": "VETO", "confidence": 5, "reason": "x", "sources": []})
    found = await reviewer(FakeClaude(stream(raw=raw))).review_all(signals(1), 0)
    assert found["T-0"].decision == "VETO"


@pytest.mark.parametrize(("error", "why"), [(ReviewTimeout(), "timeout"), (OSError(), "error (OSError)")])
async def test_timeouts_and_errors_mean_no_review(error: Exception, why: str) -> None:
    found = await reviewer(FakeClaude(error)).review_all(signals(1), 0)
    assert found["T-0"].details["why"] == why
    assert found["T-0"].line() == f"Claude review: none ({why})"


# --- limits -------------------------------------------------------------------------


async def test_the_daily_limit_goes_to_the_first_signals() -> None:
    fake = FakeClaude()
    found = await reviewer(fake).review_all(signals(4), 8)
    assert [found[f"T-{n}"].status for n in range(4)] == [
        "reviewed", "reviewed", "no review", "no review",
    ]
    assert found["T-3"].details == {"why": "daily limit"}
    assert len(fake.reviews) == 2


async def test_no_login_check_or_prompt_once_the_limit_is_used() -> None:
    fake = FakeClaude()
    found = await reviewer(fake).review_all(signals(2), 10)
    assert fake.calls == []
    assert {r.details["why"] for r in found.values()} == {"daily limit"}


async def test_at_most_two_run_at_once() -> None:
    fake = FakeClaude(delay=0.05)
    found = await reviewer(fake).review_all(signals(5), 0)
    assert len(found) == 5 and fake.most == 2


# --- running the real process (not claude) -------------------------------------------


async def test_a_slow_process_is_stopped(tmp_path: Path) -> None:
    with pytest.raises(ReviewTimeout):
        await run_command(
            [sys.executable, "-c", "import time; time.sleep(30)"], b"", {"SYSTEMROOT": "C:\\Windows"} | dict(__import__("os").environ), tmp_path, 1
        )


async def test_the_process_gets_stdin_and_only_its_output_is_kept(tmp_path: Path) -> None:
    code = "import sys; data = sys.stdin.read(); print('err', file=sys.stderr); print(data.upper())"
    import os

    result = await run_command([sys.executable, "-c", code], b"hello", dict(os.environ), tmp_path, 30)
    assert result == (0, b"HELLO" + os.linesep.encode())
