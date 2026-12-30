"""Explicit migrations. Configure AMKA_DATABASE_URL; no default DB."""

from alembic import context
from sqlalchemy import create_engine, pool

from amka.infrastructure.database.models import Base
from amka.infrastructure.database.session import database_connect_args, database_url

config = context.config
target_metadata = Base.metadata


def migrate_offline():
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def migrate_online():
    engine = create_engine(
        database_url(),
        poolclass=pool.NullPool,
        hide_parameters=True,
        connect_args=database_connect_args(),
    )
    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, compare_type=True
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    migrate_offline()
else:
    migrate_online()
