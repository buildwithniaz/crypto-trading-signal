"""A database user that can only read. Used by the Postgres MCP."""

import psycopg
from psycopg import sql
from sqlalchemy import Engine


def ensure_readonly_role(engine: Engine, role: str, password: str) -> None:
    """Create the role, or reset an existing one to exactly these limits.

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
                sql.SQL("ALTER ROLE {} SET statement_timeout = '30s'").format(name),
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
                sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA public TO {}").format(name),
                # Also covers tables added by later migrations.
                sql.SQL(
                    "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                    "GRANT SELECT ON TABLES TO {}"
                ).format(owner, name),
            ]
            for statement in statements:
                cursor.execute(statement)
        connection.commit()
    finally:
        connection.close()  # rolls back if anything above failed
