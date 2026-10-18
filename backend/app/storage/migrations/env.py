"""Alembic environment. Offline and online runs share the same metadata and URL logic."""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import get_settings
from app.storage import models
from app.storage.db import make_engine, resolve_database_url

config = context.config
target_metadata = models.Base.metadata


def _url() -> str:
    # A caller (tests, scripts) may set `sqlalchemy.url`; otherwise use the app settings.
    return config.get_main_option("sqlalchemy.url") or resolve_database_url(
        get_settings().database_url
    )


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    explicit = config.get_main_option("sqlalchemy.url")
    if explicit:
        engine = engine_from_config(
            {"sqlalchemy.url": explicit}, prefix="sqlalchemy.", poolclass=pool.NullPool
        )
    else:
        engine = make_engine(_url())  # same PRAGMAs (foreign keys on) as the app
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
