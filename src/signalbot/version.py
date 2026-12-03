"""Identify the exact code used for a result."""

import hashlib
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from signalbot.config import PROJECT_ROOT

# Changing any file here could change a result, so it counts as new rules.
RULE_PACKAGES = ("marketdata", "features", "regime", "setups", "backtest", "research")


@dataclass(frozen=True)
class CodeVersion:
    commit: str
    uncommitted_changes: bool
    rules: str  # fingerprint of the code in RULE_PACKAGES

    def as_dict(self) -> dict[str, str | bool]:
        return asdict(self)


def rules_fingerprint(source: Path = PROJECT_ROOT / "src" / "signalbot") -> str:
    digest = hashlib.sha256()
    files = sorted(path for name in RULE_PACKAGES for path in (source / name).rglob("*.py"))
    for path in files:
        digest.update(path.relative_to(source).as_posix().encode())
        # Git may change line endings, which doesn't change the code.
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def code_version() -> CodeVersion:
    return CodeVersion(
        commit=_git("rev-parse", "HEAD"),
        uncommitted_changes=bool(_git("status", "--porcelain")),
        rules=rules_fingerprint(),
    )


def last_change(path: Path) -> str:
    """The latest commit that changed this file."""
    return _git("log", "-1", "--format=%H", "--", str(path))


def _git(*arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()
