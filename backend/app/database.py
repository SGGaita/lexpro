from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

connect_args: dict = {}
if settings.db_requires_ssl:
    connect_args["ssl"] = "require"
if settings.db_uses_pooler:
    # Transaction-mode poolers (Neon -pooler, PgBouncer) can't keep prepared statements.
    connect_args["statement_cache_size"] = 0
    connect_args["prepared_statement_cache_size"] = 0

# Serverless (Vercel Fluid compute) runs many short-lived instances: keep each pool small
# so the database's connection limit isn't exhausted. Containers keep the larger pool.
_pool = dict(pool_size=3, max_overflow=2, pool_recycle=300) if settings.on_vercel else dict(pool_size=10, max_overflow=20)

engine = create_async_engine(
    settings.async_database_url,
    echo=settings.DEBUG,
    pool_pre_ping=True,
    connect_args=connect_args,
    **_pool,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)

class Base(DeclarativeBase):
    pass

async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
