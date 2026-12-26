"""Alembic environment: migrations always run as wf_owner, which owns every table.

The URL is the derived wf_owner URL for workflow_engine. Tests pass their own URL through
``config.attributes["database_url"]`` to migrate workflow_engine_test instead.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import DatabaseSettings
from app.models import Base

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logging", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _owner_url() -> str:
    url = config.attributes.get("database_url")
    if url is None:
        url = DatabaseSettings().role_url("wf_owner").get_secret_value()
    return url


def run_migrations_offline() -> None:
    context.configure(url=_owner_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_owner_url(), poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
