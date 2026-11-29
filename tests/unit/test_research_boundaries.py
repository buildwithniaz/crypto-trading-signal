"""Research code can't reach original open interest, except by deliberate tricks.

This covers normal code paths. The database login is the second barrier: it
can't read the original table at all (see test_oi_access.py).
"""

import ast
from pathlib import Path

import pytest

from signalbot.config import PROJECT_ROOT

SOURCE = PROJECT_ROOT / "src" / "signalbot"
# Packages that don't exist yet are covered as soon as they're added.
PACKAGES = ("marketdata", "features", "regime", "setups", "scanner", "backtest", "research")
OI_MODULE = SOURCE / "marketdata" / "oi.py"

FORBIDDEN_MODULES = (
    "signalbot.collector",
    "signalbot.db.repository",
    "signalbot.db.models",
    "importlib",
    "psycopg",
    "subprocess",
)
# DatabaseSettings is the owner's login.
FORBIDDEN_NAMES = {"DatabaseSettings", "Repository", "OpenInterest", "__import__", "eval", "exec"}
OI_TEXT = ("open_interest", "binance-vision:metrics", "oi_shift_checks")


def _docstrings(tree: ast.AST) -> set[int]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            if ast.get_docstring(node, clean=False) is not None:
                found.add(id(node.body[0].value))
    return found


def violations(code: str, *, is_oi_module: bool = False) -> list[str]:
    tree = ast.parse(code)
    docstrings = _docstrings(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.append("relative import")
            # Also catches "from signalbot.db import repository".
            modules = [node.module or ""] + [f"{node.module}.{a.name}" for a in node.names]
            found += [a.name for a in node.names if a.name in FORBIDDEN_NAMES]
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            found.append(node.id)
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_NAMES:
            found.append(node.attr)
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            text = node.value.lower()
            if is_oi_module:
                text = text.replace("research.usable_open_interest", "")
                text = text.replace("binance-vision:metrics-verified", "")
            found += [word for word in OI_TEXT if word in text]
        found += [
            module
            for module in modules
            if any(module == name or module.startswith(f"{name}.") for name in FORBIDDEN_MODULES)
        ]
    return found


def research_files() -> list[Path]:
    return sorted(path for name in PACKAGES for path in (SOURCE / name).rglob("*.py"))


def test_there_is_something_to_check() -> None:
    assert OI_MODULE in research_files()


@pytest.mark.parametrize("path", research_files(), ids=lambda p: str(p.relative_to(SOURCE)))
def test_research_code_stays_within_its_limits(path: Path) -> None:
    code = path.read_text(encoding="utf-8")
    assert violations(code, is_oi_module=path == OI_MODULE) == []


@pytest.mark.parametrize(
    "code",
    [
        "from signalbot.db.repository import Repository",
        "from signalbot.db import repository",
        "from signalbot.db import models as m",
        "import signalbot.db.repository as r",
        "import signalbot.collector.oi_archive",
        "from signalbot.collector import oi_verify",
        "from signalbot.config import DatabaseSettings",
        "import signalbot.config as c\nc.DatabaseSettings()",
        "from ..db import repository",
        "import importlib\nimportlib.import_module('x')",
        "__import__('x')",
        "import psycopg",
        "query = 'SELECT * FROM open_interest'",
        "query = f'SELECT * FROM public.OPEN_INTEREST WHERE x = {1}'",
        "source = 'binance-vision:metrics'",
        "query = 'SELECT * FROM research.usable_open_interest'",
    ],
)
def test_checker_catches_each_way_around_it(code: str) -> None:
    assert violations(code)


@pytest.mark.parametrize(
    "code",
    [
        "q = 'SELECT * FROM public.open_interest'",
        "source = 'binance-vision:metrics'",
        "from signalbot.db.repository import Repository",
    ],
)
def test_even_the_oi_module_cannot_use_original_data(code: str) -> None:
    assert violations(code, is_oi_module=True)
