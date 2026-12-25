"""Alembic runs this file for every migration command. It connects to the same database as the app."""

from logging.config import fileConfig

from alembic import context

from app import models  # noqa: F401  importing models registers every table on the metadata below
from app.database import (
    FINAL_DATABASE_URL,
    BaseClassForEveryDatabaseTable,
    database_engine,
    wait_until_no_other_copy_sets_up_the_database,
)

alembic_config = context.config
if alembic_config.config_file_name is not None:
    fileConfig(alembic_config.config_file_name)

TABLE_DEFINITIONS_FROM_OUR_MODELS = BaseClassForEveryDatabaseTable.metadata


def write_migration_sql_to_screen_without_a_database() -> None:
    """'alembic upgrade head --sql': prints the SQL instead of running it (handy for reviewing)."""
    context.configure(
        url=FINAL_DATABASE_URL,
        target_metadata=TABLE_DEFINITIONS_FROM_OUR_MODELS,
        literal_binds=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_against_the_live_database() -> None:
    with database_engine.connect() as live_connection:
        context.configure(
            connection=live_connection,
            target_metadata=TABLE_DEFINITIONS_FROM_OUR_MODELS,
            compare_type=True,
            render_as_batch=live_connection.dialect.name == "sqlite",  # SQLite can't ALTER columns directly
        )
        with context.begin_transaction():
            wait_until_no_other_copy_sets_up_the_database(live_connection)
            context.run_migrations()


if context.is_offline_mode():
    write_migration_sql_to_screen_without_a_database()
else:
    run_migrations_against_the_live_database()
