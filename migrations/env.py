from logging.config import fileConfig
from urllib.parse import parse_qs, urlsplit

from alembic import context
from sqlalchemy import engine_from_config, pool

from backend.config import APP_ENV, MIGRATION_DATABASE_URL
from backend.db import Base
from backend import models  # noqa: F401

config = context.config
if APP_ENV == "production":
    migration_parts = urlsplit(MIGRATION_DATABASE_URL)
    migration_sslmode = parse_qs(migration_parts.query).get("sslmode", [""])[0].lower()
    if migration_parts.scheme not in {"postgresql+psycopg", "postgresql"} or migration_sslmode not in {"require", "verify-ca", "verify-full"}:
        raise RuntimeError("Production MIGRATION_DATABASE_URL must be PostgreSQL with TLS enabled")
config.set_main_option("sqlalchemy.url", MIGRATION_DATABASE_URL.replace("%", "%%"))
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(url=MIGRATION_DATABASE_URL, target_metadata=target_metadata, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section, {}), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
