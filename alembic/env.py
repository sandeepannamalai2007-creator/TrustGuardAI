import os
import sys
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + "/../backend")

from config import settings
from database import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_url():
    url = settings.DATABASE_URL
    is_prod = settings.ENV.lower() == "production"
    if not url:
        if is_prod:
            raise RuntimeError(
                "🔴 ALEMBIC MIGRATION FAILURE: DATABASE_URL is missing in production mode. "
                "Silent fallback to local SQLite is strictly forbidden in production."
            )
        base_dir = os.path.dirname(os.path.abspath(__file__))
        # Same override as backend/database.py, so migrations and the app use one file.
        sqlite_path = os.environ.get("TRUSTGUARD_SQLITE_PATH") or os.path.abspath(os.path.join(base_dir, "..", "trustguard.db"))
        url = f"sqlite:///{sqlite_path}"
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    # SQLAlchemy 2.1 defaults postgresql:// to psycopg 3; this project ships psycopg2.
    url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return url



def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = get_url()
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
