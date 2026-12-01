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

PATH = PROJECT_ROOT / "migrations" / "versions" / "0008_telegram_bot.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0008", PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def as_sql(step: str) -> str:
    output = io.StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        getattr(load(), step)()
    return output.getvalue()


def normal(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def test_the_migration_creates_exactly_the_tables_the_bot_uses() -> None:
    created = normal(as_sql("upgrade"))
    for table in metadata.sorted_tables:
        wanted = normal(str(CreateTable(table).compile(dialect=postgresql.dialect())))
        assert wanted in created, table.name
    assert created.count("CREATE TABLE") == len(metadata.tables) == len(BOT_TABLES)
    assert created.startswith("CREATE SCHEMA bot;")


def test_it_only_changes_the_bots_own_schema() -> None:
    for step in ("upgrade", "downgrade"):
        sql = as_sql(step)
        assert "public." not in sql
        assert "research." not in sql
    assert re.findall(r"DROP TABLE (\S+);", as_sql("downgrade")) == [
        f"bot.{name}" for name in load().TABLES
    ]


def test_it_follows_the_latest_migration() -> None:
    module = load()
    assert (module.revision, module.down_revision) == ("0008", "0007")
    names = sorted(path.name for path in PATH.parent.glob("0*.py"))
    assert names[-1] == PATH.name


def test_the_bot_can_only_change_what_it_needs_to() -> None:
    tables = {table.name: table for table in metadata.tables.values()}
    assert set(BOT_TABLES) == set(tables)
    assert "signal_events" not in BOT_UPDATES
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
