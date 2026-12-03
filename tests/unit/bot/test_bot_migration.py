"""Migration 0008 and the bot's login, checked without a database.

Migration 0008 hasn't been run. These tests only create its SQL as text.
"""

import importlib.util
import io
import re
from types import ModuleType

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from signalbot.bot.store import metadata
from signalbot.config import PROJECT_ROOT
from signalbot.db.readonly import (
    BOT_OI_COLUMNS,
    BOT_RELATIONS,
    BOT_TABLES,
    BOT_UPDATES,
    RESEARCH_RELATIONS,
)

VERSIONS = PROJECT_ROOT / "migrations" / "versions"
PATH = VERSIONS / "0008_telegram_bot.py"
LIVE = VERSIONS / "0009_live_observation.py"


def load(path: object = PATH) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"migration_{id(path)}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def as_sql(step: str, path: object = PATH) -> str:
    output = io.StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        getattr(load(path), step)()
    return output.getvalue()


def normal(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def test_the_migrations_create_exactly_the_tables_the_bot_uses() -> None:
    first, live = normal(as_sql("upgrade")), normal(as_sql("upgrade", LIVE))
    # 0009 adds one column to the signals table that 0008 made.
    added = "ALTER TABLE bot.signals ADD COLUMN message_key TEXT;"
    assert added in live
    for table in metadata.sorted_tables:
        wanted = str(CreateTable(table).compile(dialect=postgresql.dialect()))
        if table.name == "signals":
            wanted = wanted.replace("\n\tmessage_key TEXT, ", "\n\t")
        wanted = normal(wanted)
        assert wanted in first or wanted in live, table.name
    created = first.count("CREATE TABLE") + live.count("CREATE TABLE")
    assert created == len(metadata.tables) == len(BOT_TABLES) == 8
    assert first.startswith("CREATE SCHEMA bot;")


def test_it_only_changes_the_bots_own_schema() -> None:
    for step, path in [(s, p) for s in ("upgrade", "downgrade") for p in (PATH, LIVE)]:
        sql = as_sql(step, path)
        assert "public." not in sql
        assert "research." not in sql
    assert re.findall(r"DROP TABLE (\S+);", as_sql("downgrade")) == [
        f"bot.{name}" for name in load().TABLES
    ]


def test_they_follow_the_latest_migrations() -> None:
    module = load()
    assert (module.revision, module.down_revision) == ("0008", "0007")
    live = load(LIVE)
    assert (live.revision, live.down_revision) == ("0009", "0008")
    names = sorted(path.name for path in VERSIONS.glob("0*.py"))
    assert names[-1] == LIVE.name


def test_the_bot_can_only_change_what_it_needs_to() -> None:
    tables = {table.name: table for table in metadata.tables.values()}
    assert set(BOT_TABLES) == set(tables)
    for table in ("signal_events", "reviews", "scan_runs"):
        assert table not in BOT_UPDATES
    for name, columns in BOT_UPDATES.items():
        assert set(columns) <= set(tables[name].columns.keys())
    fixed = {"key", "kind", "text", "content_hash", "signal_id", "created_at"}
    assert fixed.isdisjoint(BOT_UPDATES["messages"])
    assert {"labelled", "strategy", "variant", "plan"}.isdisjoint(BOT_UPDATES["signals"])


def test_the_bot_cannot_read_open_interest_values() -> None:
    assert {"amount", "value"}.isdisjoint(BOT_OI_COLUMNS)
    assert ("public", "open_interest") not in BOT_RELATIONS
    assert all(schema == "public" for schema, _ in BOT_RELATIONS)
    # And research can't read the bot's results.
    assert all(schema != "bot" for schema, _ in RESEARCH_RELATIONS)
