"""Database users that can only read: one for the Postgres MCP, one for research."""

from collections.abc import Callable, Sequence

import psycopg
from psycopg import sql
from sqlalchemy import Engine, text

# Everything the research user may read. Open interest is only in the filtered
# view, so the original archive can't be read with this user.
RESEARCH_RELATIONS = (
    ("public", "candles"),
    ("public", "funding_rates"),
    ("public", "instruments"),
    ("public", "data_gaps"),
    ("public", "universe_snapshots"),
    ("public", "universe_members"),
    ("research", "usable_open_interest"),
    # These reject anything from the holdout (see migration 0007).
    ("research", "past_watchlists"),
    ("research", "candles_15m"),
    ("research", "funding_rates"),
    ("research", "funding_gaps"),
)


class UnsafeResearchLogin(RuntimeError):
    """This database user can read more than research code is allowed to."""


def ensure_readonly_role(engine: Engine, role: str, password: str) -> None:
    """Create the MCP's role, which can read every public table, or reset it."""

    def grants(name: sql.Identifier, owner: sql.Identifier) -> Sequence[sql.Composed]:
        return [
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA public TO {}").format(name),
            # Also covers tables added by later migrations.
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                "GRANT SELECT ON TABLES TO {}"
            ).format(owner, name),
        ]

    _ensure_role(engine, role, password, "30s", grants)


def ensure_research_role(engine: Engine, role: str, password: str) -> None:
    """Create the research role, or reset it. New tables are never added automatically."""

    def grants(name: sql.Identifier, owner: sql.Identifier) -> Sequence[sql.Composed]:
        return [
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                "REVOKE ALL ON TABLES FROM {}"
            ).format(owner, name),
            sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA research FROM {}").format(name),
            sql.SQL("GRANT USAGE ON SCHEMA research TO {}").format(name),
            *(
                sql.SQL("GRANT SELECT ON {} TO {}").format(sql.Identifier(*relation), name)
                for relation in RESEARCH_RELATIONS
            ),
        ]

    # Longer than the MCP's limit, because backtests load years of candles.
    _ensure_role(engine, role, password, "300s", grants)


def require_research_login(engine: Engine) -> None:
    """Refuse any user that can read the original open interest, such as the owner."""
    with engine.connect() as connection:
        user, unsafe = connection.execute(
            text(
                "SELECT current_user, bool_or(has_table_privilege(c.oid, 'SELECT')) "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname = 'open_interest'"
            )
        ).one()
    # None means the table wasn't found, so nothing was proved.
    if unsafe is not False:
        raise UnsafeResearchLogin(
            f"{user} can read the original open interest: use the research database user"
        )


def _ensure_role(
    engine: Engine,
    role: str,
    password: str,
    statement_timeout: str,
    grants: Callable[[sql.Identifier, sql.Identifier], Sequence[sql.Composed]],
) -> None:
    """Create a read-only role, or reset an existing one to exactly these limits.

    What it can't do is enforced by its missing privileges. The read-only
    default is only an extra safeguard, because a session can turn it off.
    """
    connection = engine.raw_connection()
    try:
        driver: psycopg.Connection = connection.driver_connection
        name = sql.Identifier(role)
        database = sql.Identifier(driver.info.dbname)
        owner = sql.Identifier(driver.info.user)
        # Send only the SCRAM hash, so the password can't end up in server logs.
        hashed = driver.pgconn.encrypt_password(
            password.encode(), role.encode(), b"scram-sha-256"
        ).decode()

        with driver.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
            if cursor.fetchone() is None:
                cursor.execute(sql.SQL("CREATE ROLE {}").format(name))
            cursor.execute(
                "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member "
                "WHERE r.rolname = %s",
                (role,),
            )
            if cursor.fetchone() != (0,):
                raise RuntimeError(f"{role} belongs to another role and could inherit its rights")

            statements = [
                sql.SQL(
                    "ALTER ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 8 PASSWORD {}"
                ).format(name, sql.Literal(hashed)),
                sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(name),
                sql.SQL("ALTER ROLE {} SET statement_timeout = {}").format(
                    name, sql.Literal(statement_timeout)
                ),
                sql.SQL(
                    "ALTER ROLE {} SET idle_in_transaction_session_timeout = '60s'"
                ).format(name),
                # Everyone can create temporary tables by default.
                sql.SQL("REVOKE TEMPORARY ON DATABASE {} FROM PUBLIC").format(database),
                sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC"),
                sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(name),
                sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}").format(name),
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, name),
                sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(name),
                *grants(name, owner),
            ]
            for statement in statements:
                cursor.execute(statement)
        connection.commit()
    finally:
        connection.close()  # rolls back if anything above failed
