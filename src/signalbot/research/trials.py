"""A log of every backtest, kept in git. Lines are only ever added.

Each run is logged before it starts and again when it ends, so failed runs
can't disappear. Each line includes the previous line's hash, so changing or
removing an earlier line is detected. Only git history can show whether the
last lines were removed or the whole file was replaced.
"""

import hashlib
import json
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from signalbot.config import PROJECT_ROOT

TRIAL_LOG = PROJECT_ROOT / "docs" / "phase-2-trials.jsonl"
FIRST = "0" * 64


class TrialLogChanged(RuntimeError):
    """An earlier line was changed, or a line is missing."""


@dataclass(frozen=True)
class Trial:
    """What was tested. If any of these change, it's a new variant."""

    strategy: str
    variant: str
    filters: str  # none, funding, oi, or funding+oi
    rules: str  # fingerprint of the code
    settings: str  # fingerprint of the settings


@dataclass(frozen=True)
class TrialCounts:
    variants: int  # unique trials, whether they finished or not
    runs: int
    failed: int  # includes runs that never finished


class TrialLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def record(self, trial: Trial, details: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
        """Log the start, then the result. Add the result to the yielded dict.

        `details` describes this run: its purpose, dates, entry delay, slippage,
        data and code version. The same trial with different details is a rerun.
        """
        run = uuid.uuid4().hex
        self._append(
            {"event": "started", "run": run, "trial": asdict(trial), "details": dict(details)}
        )
        result: dict[str, Any] = {}
        try:
            yield result
        except BaseException as error:
            self._append(
                {"event": "failed", "run": run, "error": f"{type(error).__name__}: {error}"}
            )
            raise
        self._append({"event": "finished", "run": run, "result": result})

    def entries(self) -> list[dict[str, Any]]:
        """Every entry, after checking that none was changed."""
        if not self.path.exists():
            return []
        found = []
        previous = FIRST
        text = self.path.read_text(encoding="utf-8")
        if text and not text.endswith("\n"):
            raise TrialLogChanged("the last line is incomplete")
        for number, line in enumerate(text.splitlines(), start=1):
            try:
                entry = json.loads(line)
                unchanged = entry["previous"] == previous
            except (ValueError, KeyError, TypeError) as error:
                raise TrialLogChanged(f"line {number} can't be read") from error
            if not unchanged:
                raise TrialLogChanged(f"line {number} doesn't follow the line before it")
            found.append(entry)
            previous = _hash(line)
        return found

    def counts(self) -> TrialCounts:
        entries = self.entries()
        started = {e["run"]: e["trial"] for e in entries if e["event"] == "started"}
        finished = {e["run"] for e in entries if e["event"] == "finished"}
        unique = {json.dumps(trial, sort_keys=True) for trial in started.values()}
        return TrialCounts(len(unique), len(started), len(started.keys() - finished))

    def _append(self, entry: dict[str, Any]) -> None:
        self.entries()  # never add to a log that was changed
        lines = []
        if self.path.exists():
            lines = self.path.read_text(encoding="utf-8").splitlines()
        content = {
            "time": datetime.now(UTC).isoformat(),
            **entry,
            "previous": _hash(lines[-1]) if lines else FIRST,
        }
        # allow_nan=False: NaN isn't valid JSON.
        line = json.dumps(content, sort_keys=True, allow_nan=False)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as file:
            file.write(line + "\n")


def _hash(line: str) -> str:
    return hashlib.sha256(line.encode()).hexdigest()
