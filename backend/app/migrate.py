"""Apply Alembic migrations.

Used two ways:
* ``python -m app.migrate`` before the server starts (Docker entrypoint, CI, local dev).
* ``await run_migrations()`` from the app's startup hook when ``RUN_MIGRATIONS_ON_STARTUP``
  is true (the default). On Vercel there is no entrypoint to hook into, so each cold
  start checks the schema; once it is current this costs one query.

A transaction-scoped advisory lock means only one instance migrates at a time, and it
works through transaction-mode poolers such as Neon's ``-pooler`` endpoint.

Databases created before migrations existed (by ``Base.metadata.create_all``) have the
tables but no ``alembic_version``; they are stamped at the baseline revision first.
"""
import asyncio
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

log = logging.getLogger("lexpro.migrate")

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
BASELINE = "0001"
LOCK_KEY = 4_740_101  # arbitrary, constant: "LexPro migrations"


def _config(connection: Connection) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["connection"] = connection
    cfg.attributes["configure_logger"] = False
    return cfg


_HEAD = None


def head_revision() -> str:
    global _HEAD
    if _HEAD is None:
        cfg = Config(str(ALEMBIC_INI))
        _HEAD = ScriptDirectory.from_config(cfg).get_current_head()
    return _HEAD


def _upgrade(connection: Connection) -> None:
    cfg = _config(connection)
    tables = set(inspect(connection).get_table_names())
    if "alembic_version" not in tables and "tenants" in tables:
        log.warning("Existing schema without migration history: stamping baseline %s", BASELINE)
        command.stamp(cfg, BASELINE)

    head = ScriptDirectory.from_config(cfg).get_current_head()
    current = MigrationContext.configure(connection).get_current_revision()
    if current == head:
        return
    log.warning("Migrating database %s -> %s", current, head)
    command.upgrade(cfg, "head")


async def run_migrations(engine=None) -> None:
    if engine is None:
        from app.database import engine
    async with engine.connect() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_KEY})
        await conn.run_sync(_upgrade)
        await conn.commit()  # also releases the lock


def main() -> None:
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from app.config import settings
    from app.database import connect_args

    logging.basicConfig(level=logging.INFO)
    engine = create_async_engine(settings.async_database_url, poolclass=NullPool, connect_args=connect_args)

    async def go():
        try:
            await run_migrations(engine)
        finally:
            await engine.dispose()

    asyncio.run(go())
    print("Database is up to date.")


if __name__ == "__main__":
    main()
