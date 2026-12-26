"""Create the ask page's database login, which can only read the tables the page needs.

Set NBAF_ASK_POSTGRES_URL first; its username must be nbaforecast_ask. Run it after the
migrations, from backend/:

    uv run python ../scripts/create_ask_role.py

Safe to run again: it resets the password and gives the login exactly the access below.
"""

import psycopg
from nbaforecast.ask.database import STATEMENT_TIMEOUT_SECONDS
from nbaforecast.ask.tables import ASK_TABLES, HIDDEN_COLUMNS
from nbaforecast.config.settings import get_settings
from nbaforecast.storage.models import Base
from psycopg import sql
from sqlalchemy.engine import make_url

# The only login this script may create or change.
ROLE_NAME = "nbaforecast_ask"
CONNECTION_LIMIT = 10
TEMP_FILE_LIMIT = "100MB"


def main() -> None:
    settings = get_settings()
    if not settings.ask_postgres_url:
        raise SystemExit("Set NBAF_ASK_POSTGRES_URL first.")
    admin_url = make_url(settings.postgres_url)
    ask_url = make_url(settings.ask_postgres_url)
    if ask_url.username != ROLE_NAME or not ask_url.password:
        raise SystemExit(f"NBAF_ASK_POSTGRES_URL must use the login {ROLE_NAME}, with a password.")

    role = sql.Identifier(ROLE_NAME)
    admin_dsn = admin_url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(admin_dsn) as connection:
        exists = connection.execute(
            "SELECT rolsuper FROM pg_roles WHERE rolname = %s", (ROLE_NAME,)
        ).fetchone()
        if exists and exists[0]:
            raise SystemExit(f"{ROLE_NAME} is a superuser, so this script didn't make it.")
        if not exists:
            connection.execute(sql.SQL("CREATE ROLE {}").format(role))
        connection.execute(
            sql.SQL(
                "ALTER ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT"
                " NOREPLICATION NOBYPASSRLS CONNECTION LIMIT {} PASSWORD {}"
            ).format(role, sql.Literal(CONNECTION_LIMIT), sql.Literal(ask_url.password))
        )
        connection.execute(
            sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role)
        )
        connection.execute(
            sql.SQL("ALTER ROLE {} SET statement_timeout = {}").format(
                role, sql.Literal(f"{STATEMENT_TIMEOUT_SECONDS}s")
            )
        )
        connection.execute(
            sql.SQL("ALTER ROLE {} SET temp_file_limit = {}").format(
                role, sql.Literal(TEMP_FILE_LIMIT)
            )
        )
        # This also takes away access to single columns.
        connection.execute(
            sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(role)
        )
        connection.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
        for table in sorted(ASK_TABLES):
            columns = [
                sql.Identifier(column.name)
                for column in Base.metadata.tables[table].columns
                if column.name not in HIDDEN_COLUMNS.get(table, set())
            ]
            connection.execute(
                sql.SQL("GRANT SELECT ({}) ON {} TO {}").format(
                    sql.SQL(", ").join(columns), sql.Identifier(table), role
                )
            )
    print(f"{ROLE_NAME} can read: {', '.join(sorted(ASK_TABLES))}")


if __name__ == "__main__":
    main()
