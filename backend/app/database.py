"""Database connection: SQLite on your laptop, Supabase Postgres in production (same code for both)."""

from collections.abc import Iterator

from sqlalchemy import Connection, MetaData, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.settings import app_settings

SUPABASE_TRANSACTION_POOLER_PORT = 6543
SECONDS_TO_WAIT_FOR_A_CONNECTION = 5  # so a database that is down gives an error, not a page that never loads
# Any fixed number works. Whoever holds this lock may change the tables or fill the empty database; other copies wait.
LOCK_NUMBER_FOR_SETTING_UP_THE_DATABASE = 726_449


def convert_database_url_into_format_sqlalchemy_understands(database_url: str) -> str:
    # Supabase hands out "postgres://..." or "postgresql://..." URLs. SQLAlchemy needs the driver named,
    # and our driver is psycopg (version 3), so the URL must start with "postgresql+psycopg://".
    if database_url.startswith("postgres://"):
        database_url = "postgresql://" + database_url[len("postgres://") :]
    if database_url.startswith("postgresql://"):
        database_url = "postgresql+psycopg://" + database_url[len("postgresql://") :]
    return database_url


FINAL_DATABASE_URL = convert_database_url_into_format_sqlalchemy_understands(app_settings.database_connection_url)
DATABASE_IS_SQLITE = FINAL_DATABASE_URL.startswith("sqlite")
DATABASE_IS_SUPABASE_TRANSACTION_POOLER = make_url(FINAL_DATABASE_URL).port == SUPABASE_TRANSACTION_POOLER_PORT


def build_engine_options_that_suit_this_kind_of_database() -> dict:
    if DATABASE_IS_SQLITE:
        # FastAPI runs routes in several threads; SQLite blocks that unless told it's fine.
        return {"connect_args": {"check_same_thread": False}}
    if DATABASE_IS_SUPABASE_TRANSACTION_POOLER:
        # Supabase's transaction pooler (port 6543) already pools connections and can't handle
        # prepared statements, so: no second pool on our side, and prepared statements switched off.
        return {
            "poolclass": NullPool,
            "connect_args": {"prepare_threshold": None, "connect_timeout": SECONDS_TO_WAIT_FOR_A_CONNECTION},
        }
    # Direct connection or Supabase session pooler (port 5432): keep a small pool of open connections.
    return {
        "pool_size": app_settings.max_database_connections,
        "max_overflow": 0,
        "connect_args": {"connect_timeout": SECONDS_TO_WAIT_FOR_A_CONNECTION},
    }


database_engine = create_engine(
    FINAL_DATABASE_URL,
    pool_pre_ping=True,
    **build_engine_options_that_suit_this_kind_of_database(),
)

if DATABASE_IS_SQLITE:

    @event.listens_for(database_engine, "connect")
    def turn_on_foreign_key_checks_because_sqlite_skips_them_by_default(raw_sqlite_connection, _connection_record):
        sqlite_cursor = raw_sqlite_connection.cursor()
        sqlite_cursor.execute("PRAGMA foreign_keys=ON")
        sqlite_cursor.close()


def wait_until_no_other_copy_sets_up_the_database(connection_or_session: Connection | Session) -> None:
    """Three copies that start together would all create the same tables and crash. Postgres gives the lock back by itself when
    the transaction ends, even if this copy is killed. SQLite is only used by one copy, so it needs none."""
    if not DATABASE_IS_SQLITE:
        lock_until_this_transaction_ends = text("SELECT pg_advisory_xact_lock(:lock_number)")
        connection_or_session.execute(lock_until_this_transaction_ends, {"lock_number": LOCK_NUMBER_FOR_SETTING_UP_THE_DATABASE})


create_database_session = sessionmaker(bind=database_engine, autoflush=False, expire_on_commit=False)


# Postgres needs a name for every index and constraint. Fixed naming rules give the same names on every
# machine, so Alembic migrations can find and change them later.
CONSTRAINT_NAMING_RULES_SO_MIGRATIONS_ARE_PREDICTABLE = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class BaseClassForEveryDatabaseTable(DeclarativeBase):
    metadata = MetaData(naming_convention=CONSTRAINT_NAMING_RULES_SO_MIGRATIONS_ARE_PREDICTABLE)


def give_each_request_its_own_database_session_and_close_it_after() -> Iterator[Session]:
    database_session = create_database_session()
    try:
        yield database_session
    finally:
        database_session.close()
