"""The bot's tables, login, lock and queries, using a real PostgreSQL login."""

import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from psycopg import errors, sql
from sqlalchemy import URL, Engine, insert, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from signalbot.bot.data import MarketData
from signalbot.bot.model import DataPoint, Event, Message, MessageStatus, Signal, Status
from signalbot.bot.promotion import Setup
from signalbot.bot.store import Claimed, Store, content_hash, metadata
from signalbot.config import PROJECT_ROOT, load_config
from signalbot.db.models import (
    CollectionRun,
    UniverseMember,
    UniverseSnapshot,
)
from signalbot.db.readonly import (
    BOT_OI_COLUMNS,
    BOT_RELATIONS,
    BOT_TABLES,
    BOT_UPDATES,
    UnsafeBotLogin,
    ensure_bot_role,
    ensure_readonly_role,
    ensure_research_role,
    require_bot_login,
)
from signalbot.db.repository import Repository, Series
from signalbot.db.session import (
    BotAlreadyRunning,
    bot_lock,
    collector_lock,
    make_engine,
    migrate,
)
from signalbot.exchange.client import CandleData

PASSWORD = "test-only-password"
EXCHANGE = "binanceusdm"
COINS = ("BTC/USDT:USDT", "SOL/USDT:USDT")
T0 = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)
M15 = timedelta(minutes=15)
LABEL = "🧪 TEST — NOT VALIDATED, DO NOT TRADE"


def _drop(engine: Engine, name: str) -> None:
    connection = engine.raw_connection()
    try:
        with connection.driver_connection.cursor() as cursor:
            identifier = sql.Identifier(name)
            cursor.execute(sql.SQL("DROP OWNED BY {}").format(identifier))
            cursor.execute(sql.SQL("DROP ROLE {}").format(identifier))
        connection.commit()
    finally:
        connection.close()


@pytest.fixture
def bot(engine: Engine, database_url: URL) -> Iterator[Engine]:
    """A real bot login, with empty bot tables."""
    with engine.begin() as connection:
        assert connection.scalar(text("SELECT current_database()")).startswith("signalbot_test_")
        names = ", ".join(f"bot.{name}" for name in BOT_TABLES)
        connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    name = f"signalbot_test_bot_{uuid.uuid4().hex[:8]}"
    ensure_bot_role(engine, name, PASSWORD)
    login = make_engine(database_url.set(username=name, password=PASSWORD))
    yield login
    login.dispose()
    _drop(engine, name)


def signal(number: int = 1, **changes: object) -> Signal:
    values: dict = {
        "id": f"T-{number}",
        "setup": Setup("B-1h", "immediate-1.5R", "single"),
        "timeframe": "1h",
        "subject": COINS[1],
        "decision_time": T0 + number * M15,
        "valid_until": T0 + (number + 1) * M15,
        "labelled": True,
        "regime": "RANGE",
        "result": "REJECTED (-0.096R)",
        "evidence": ("made up", "🧪"),
        "data": (DataPoint("candles", T0, "binanceusdm:rest"),),
        "plan": {"target_r": None, "price": 0.1},
    }
    return Signal(**(values | changes))


def message(key: str = "signal:T-1", signal_id: str | None = "T-1") -> Message:
    return Message(key, "signal", f"{LABEL}\nText", signal_id, None, T0 + M15)


# --- the migration ------------------------------------------------------------


def _differences(engine: Engine) -> list:
    def only_bot(name: str | None, kind: str, _: object) -> bool:
        return name == "bot" if kind == "schema" else True

    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"include_schemas": True, "include_name": only_bot, "compare_type": True},
        )
        return compare_metadata(context, metadata)


def test_the_migration_matches_the_tables_the_bot_uses(engine: Engine) -> None:
    assert _differences(engine) == []


def test_the_migration_can_be_undone_and_run_again(database_url: URL, engine: Engine) -> None:
    """Only on the temporary test database."""
    assert database_url.database is not None
    assert database_url.database.startswith("signalbot_test_")

    def others() -> list[tuple[str, str]]:
        query = text(
            "SELECT schemaname, tablename FROM pg_tables "
            "WHERE schemaname IN ('public', 'research') ORDER BY 1, 2"
        )
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(query)]

    before = others()
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["url"] = database_url
    command.downgrade(config, "0007")
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT to_regnamespace('bot')::text")) is None
            version = connection.scalar(text("SELECT version_num FROM alembic_version"))
        assert version == "0007"
        assert others() == before
    finally:
        migrate(database_url)
    assert _differences(engine) == []
    assert others() == before


# --- saving -------------------------------------------------------------------


def test_signals_messages_and_events_are_saved_exactly(bot: Engine) -> None:
    store, made = Store(bot), signal()
    assert store.add_signal(made, Status.QUEUED, T0, message=message())
    assert not store.add_signal(made, Status.QUEUED, T0, message=message())
    stored = store.signal(made.id)
    assert stored is not None
    assert (stored.signal, stored.status) == (made, Status.QUEUED)

    claimed = store.claim("signal:T-1", T0)
    assert claimed is not None
    store.finish(claimed, MessageStatus.SENT, "sent", T0 + M15, telegram_message_id=7)
    saved = store.message("signal:T-1")
    assert saved is not None
    assert saved.message == message()
    assert (saved.status, saved.telegram_message_id) == (MessageStatus.SENT, 7)
    assert (saved.created_at, saved.finished_at) == (T0, T0 + M15)
    assert store.attempts("signal:T-1") == [("sent", None)]
    assert store.message_counts() == {"sent": 1}

    event = Event("entry", "entry", T0, T0 + M15, 100.25, "binanceusdm:rest 1m", {"a": [1, None]})
    update = Message("update:T-1:entry", "update", f"{LABEL}\nEntry", "T-1", "signal:T-1")
    change = ("T-1", Status.QUEUED, Status.OPEN, {"x": 0.1}, T0)
    assert store.change_signal(*change, events=[event], outgoing=[update], reason="why")
    assert not store.change_signal(*change, events=[event], outgoing=[update])
    changed = store.signal("T-1")
    assert changed is not None
    assert (changed.status, changed.state, changed.reason) == (Status.OPEN, {"x": 0.1}, "why")
    assert store.events("T-1") == [event]
    assert store.queued() == [update.key]
    assert [item.signal.id for item in store.active()] == ["T-1"]


def test_a_failed_change_saves_nothing(bot: Engine) -> None:
    store = Store(bot)
    store.add_signal(signal(), Status.OPEN, T0)
    event = Event("exit", "stop", T0, T0)
    update = Message("update", "update", "text", "T-1")
    with pytest.raises(IntegrityError):
        store.change_signal(
            "T-1", Status.OPEN, Status.CLOSED, {}, T0, events=[event, event], outgoing=[update]
        )
    assert store.signal("T-1").status == Status.OPEN  # type: ignore[union-attr]
    assert store.events("T-1") == []
    assert store.queued() == []


def test_future_kinds_can_be_saved(bot: Engine) -> None:
    store = Store(bot)
    plan = {"weights": {"SOL/USDT:USDT": 0.1666, "XRP/USDT:USDT": -0.1666}}
    portfolio = signal(
        2, setup=Setup("H2b", "x", "portfolio"), timeframe="1w", subject="H2b portfolio",
        plan=plan,
    )
    four_hour = signal(3, setup=Setup("H1", "x", "single"), timeframe="4h")
    for made in (portfolio, four_hour):
        assert store.add_signal(made, Status.OPEN, T0)
        assert store.signal(made.id).signal == made  # type: ignore[union-attr]


def test_settings_survive_and_can_be_changed(bot: Engine) -> None:
    store = Store(bot)
    assert not store.paused
    for value in (True, False, True):
        store.save_setting("paused", value, T0)
        assert Store(bot).paused is value


def test_interrupted_and_expired_messages_are_never_claimed_again(bot: Engine) -> None:
    store = Store(bot)
    for key in ("sending", "expired"):
        store.queue(message(key, None), T0)
    assert store.claim("sending", T0) is not None
    store.expire_queued(("signal",), T0)
    assert store.recover_interrupted(T0) == 1
    assert store.message("sending").status == MessageStatus.UNCONFIRMED  # type: ignore[union-attr]
    assert store.message("expired").status == MessageStatus.EXPIRED  # type: ignore[union-attr]
    assert store.claim("sending", T0) is None
    assert store.claim("expired", T0) is None


def test_only_one_of_many_connections_can_claim_a_message(bot: Engine) -> None:
    """All of them try at the same moment, several times."""
    workers = 8
    # The role allows 8 connections, so each worker gets exactly one.
    bot.dispose()
    stores = [Store(make_engine(bot.url)) for _ in range(workers)]
    try:
        for attempt in range(5):
            key = f"message {attempt}"
            stores[0].queue(message(key, None), T0)
            barrier = Barrier(workers)

            def claim(store: Store, key: str = key, barrier: Barrier = barrier) -> Claimed | None:
                with store.engine.connect():
                    pass  # connect first, so they all start together
                barrier.wait(timeout=30)
                return store.claim(key, T0)

            with ThreadPoolExecutor(workers) as pool:
                found = list(pool.map(claim, stores))
            assert sum(item is not None for item in found) == 1
            assert stores[0].attempts(key) == [(None, None)]
    finally:
        for store in stores:
            store.engine.dispose()


# --- permissions ----------------------------------------------------------------


def run(engine: Engine, statement: str) -> None:
    with engine.begin() as connection:
        connection.execute(text("SET default_transaction_read_only = off"))
        connection.execute(text(statement))


@pytest.fixture
def saved(bot: Engine) -> Store:
    store = Store(bot)
    store.add_signal(signal(), Status.QUEUED, T0, message=message())
    store.change_signal(
        "T-1", Status.QUEUED, Status.OPEN, {}, T0, events=[Event("entry", "entry", T0, T0)]
    )
    store.claim("signal:T-1", T0)
    store.save_setting("paused", True, T0)
    return store


@pytest.mark.parametrize(
    "statement",
    [
        *(f"DELETE FROM bot.{name}" for name in BOT_TABLES),
        *(f"TRUNCATE bot.{name}" for name in BOT_TABLES),
        *(f"DROP TABLE bot.{name}" for name in BOT_TABLES),
        "UPDATE bot.messages SET text = 'x'",
        "UPDATE bot.messages SET content_hash = 'x'",
        "UPDATE bot.messages SET key = 'x'",
        "UPDATE bot.messages SET kind = 'help'",
        "UPDATE bot.messages SET signal_id = NULL",
        "UPDATE bot.signals SET labelled = false",
        "UPDATE bot.signals SET strategy = 'x'",
        "UPDATE bot.signals SET plan = '{}'",
        "UPDATE bot.signal_events SET price = 1",
        "UPDATE bot.signal_events SET at = now()",
        "UPDATE bot.send_attempts SET started_at = now()",
        "UPDATE bot.send_attempts SET message_id = 1",
        "ALTER TABLE bot.messages ADD COLUMN x int",
        "CREATE TABLE bot.x (a int)",
        "CREATE TABLE public.x (a int)",
        "CREATE TEMP TABLE x (a int)",
        "CREATE SCHEMA x",
        "CREATE ROLE x",
        "ALTER SEQUENCE bot.messages_id_seq RESTART",
        "SELECT setval('bot.messages_id_seq', 1)",
        # The collector's data.
        "INSERT INTO public.candles SELECT * FROM public.candles",
        "UPDATE public.candles SET close = 1",
        "DELETE FROM public.candles",
        "DELETE FROM public.universe_members",
        "INSERT INTO public.collection_runs SELECT * FROM public.collection_runs",
        "SELECT drop_chunks('public.candles', older_than => now())",
        # Open interest values, research data and anything else.
        "SELECT amount FROM public.open_interest",
        "SELECT value FROM public.open_interest",
        "SELECT * FROM public.open_interest",
        "SELECT o FROM public.open_interest o",
        "SELECT count(*) FROM research.usable_open_interest",
        "SELECT count(*) FROM research.candles_15m",
        "SELECT count(*) FROM public.data_gaps",
        "SELECT rolpassword FROM pg_authid",
        "COPY (SELECT 1) TO PROGRAM 'true'",
    ],
)
def test_the_bot_cannot_do_anything_else(
    saved: Store, bot: Engine, engine: Engine, statement: str
) -> None:
    with pytest.raises(ProgrammingError) as caught:
        run(bot, statement)
    assert isinstance(caught.value.orig, errors.InsufficientPrivilege)
    with engine.connect() as connection:
        row = connection.execute(text("SELECT text, content_hash FROM bot.messages")).one()
    assert row == (message().text, content_hash(message().text))


def test_the_bots_access_is_exactly_the_approved_list(bot: Engine, engine: Engine) -> None:
    """Every table and column, not just the ones the other tests try."""
    role = bot.url.username
    tables = text(
        """
        SELECT n.nspname, c.relname, p.name
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        CROSS JOIN unnest(
            ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER']
        ) AS p (name)
        WHERE n.nspname IN ('public', 'research', 'bot') AND c.relkind IN ('r', 'p', 'v')
          AND has_table_privilege(CAST(:role AS name), c.oid, p.name)
          -- Every user can read these two views, which belong to extensions.
          AND NOT EXISTS (
            SELECT FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'e'
          )
        """
    )
    columns = text(
        """
        SELECT n.nspname, c.relname, a.attname, p.name
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        CROSS JOIN unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'REFERENCES']) AS p (name)
        WHERE n.nspname IN ('public', 'research', 'bot') AND c.relkind IN ('r', 'p', 'v')
          AND a.attnum > 0 AND NOT a.attisdropped
          AND has_column_privilege(CAST(:role AS name), c.oid, a.attnum, p.name)
          AND NOT has_table_privilege(CAST(:role AS name), c.oid, p.name)
        """
    )
    with engine.connect() as connection:
        found_tables = {tuple(row) for row in connection.execute(tables, {"role": role})}
        found_columns = {tuple(row) for row in connection.execute(columns, {"role": role})}
    assert found_tables == {
        *((schema, name, "SELECT") for schema, name in BOT_RELATIONS),
        *(("bot", name, right) for name in BOT_TABLES for right in ("SELECT", "INSERT")),
    }
    assert found_columns == {
        *(("public", "open_interest", name, "SELECT") for name in BOT_OI_COLUMNS),
        *(
            ("bot", table, name, "UPDATE")
            for table, names in BOT_UPDATES.items()
            for name in names
        ),
    }


def test_storage_chunks_are_not_a_way_around(
    bot: Engine, engine: Engine, repo: Repository
) -> None:
    write_interest(repo)
    query = text(
        "SELECT format('%I.%I', chunk_schema, chunk_name) "
        "FROM timescaledb_information.chunks WHERE hypertable_name = 'open_interest'"
    )
    with engine.connect() as connection:
        chunks = list(connection.scalars(query))
    assert chunks
    for chunk in chunks:
        with pytest.raises(ProgrammingError):
            run(bot, f"SELECT amount FROM {chunk}")


def test_the_login_check_accepts_only_the_bots_login(
    bot: Engine, engine: Engine, database_url: URL
) -> None:
    require_bot_login(bot)
    with pytest.raises(UnsafeBotLogin):
        require_bot_login(engine)  # the owner


def test_running_again_removes_extra_rights(bot: Engine, engine: Engine) -> None:
    role = bot.url.username
    assert role is not None
    for grant in (
        "DELETE ON bot.messages",
        "UPDATE (text) ON bot.messages",
        "SELECT (value) ON public.open_interest",
    ):
        with engine.begin() as connection:
            connection.exec_driver_sql(f'GRANT {grant} TO "{role}"')
        with pytest.raises(UnsafeBotLogin):
            require_bot_login(bot)
        ensure_bot_role(engine, role, PASSWORD)
        require_bot_login(bot)


@pytest.mark.parametrize("make", [ensure_readonly_role, ensure_research_role])
def test_the_mcp_and_research_logins_cannot_read_the_bots_tables(
    saved: Store, engine: Engine, database_url: URL, make
) -> None:
    name = f"signalbot_test_other_{uuid.uuid4().hex[:8]}"
    make(engine, name, PASSWORD)
    login = make_engine(database_url.set(username=name, password=PASSWORD))
    try:
        for table in BOT_TABLES:
            with pytest.raises(ProgrammingError):
                run(login, f"SELECT count(*) FROM bot.{table}")
    finally:
        login.dispose()
        _drop(engine, name)


# --- the lock -------------------------------------------------------------------


def test_only_one_bot_can_run_and_the_collector_still_can(bot: Engine, engine: Engine) -> None:
    with bot_lock(bot) as check:
        check()
        with pytest.raises(BotAlreadyRunning), bot_lock(bot):
            pass
        with collector_lock(engine) as check_collector:
            check_collector()
            check()
    with bot_lock(bot):  # released afterwards
        pass


# --- reading the collector's data -------------------------------------------------


def write_candles(repo: Repository, symbol: str, *opened: datetime) -> None:
    values = dict.fromkeys(("open", "high", "low", "close", "volume"), Decimal("1.5"))
    rows = [
        {
            "exchange": EXCHANGE,
            "symbol": symbol,
            "timeframe": "15m",
            "timestamp": time,
            "close_time": time + M15,
            "source": f"{EXCHANGE}:rest",
            **values,
        }
        for time in opened
    ]
    repo.write(Series("candles", EXCHANGE, symbol, "15m"), rows)


def write_interest(repo: Repository) -> None:
    source = f"{EXCHANGE}:rest"
    row = {
        "exchange": EXCHANGE,
        "symbol": COINS[0],
        "timeframe": "30m",
        "timestamp": T0 - 2 * M15,
        "source": source,
        "amount": Decimal(1),
        "value": Decimal(2),
    }
    repo.write(Series("open_interest", EXCHANGE, COINS[0], "30m", source), [row])


def test_the_bot_reads_what_it_needs_with_its_own_login(
    bot: Engine, engine: Engine, repo: Repository
) -> None:
    data = MarketData(bot, load_config(), EXCHANGE)
    assert data.watchlist() is None
    assert data.last_run() is None
    assert not data.has_candles_until(T0)
    assert not data.freshness(T0).all_fresh

    with engine.begin() as connection:
        snapshot = connection.scalar(
            insert(UniverseSnapshot)
            .values(exchange=EXCHANGE, as_of=T0 - timedelta(hours=1), details={})
            .returning(UniverseSnapshot.id)
        )
        connection.execute(
            insert(UniverseMember),
            [
                {"snapshot_id": snapshot, "symbol": coin, "rank": rank, "reason": "test"}
                for coin, rank in ((COINS[1], None), (COINS[0], 1))
            ],
        )
        connection.execute(
            insert(CollectionRun).values(
                id=uuid.uuid4(), command="update", exchange=EXCHANGE, status="ok",
                started_at=T0, stats={},
            )
        )
    assert data.watchlist() == (T0 - timedelta(hours=1), list(COINS))
    run_ = data.last_run()
    assert run_ is not None and (run_.started_at, run_.status) == (T0, "ok")

    write_candles(repo, COINS[0], T0 - M15, T0 - 2 * M15)
    assert not data.has_candles_until(T0)  # the other coin isn't ready
    write_candles(repo, COINS[1], T0 - M15)
    assert data.has_candles_until(T0)

    write_interest(repo)
    freshness = data.freshness(T0 + timedelta(seconds=30))
    assert freshness.watchlist_fresh
    assert freshness.counts["candles 15m"] == (2, 2)
    assert freshness.counts["open interest 30m"] == (1, 2)
    assert freshness.counts["funding"] == (0, 2)
    assert not freshness.all_fresh

    price = Decimal("1.5")
    found = data.closed_15m(COINS[0], T0 - M15, T0)
    assert found == {T0 - M15: CandleData(T0 - M15, price, price, price, price, price)}
