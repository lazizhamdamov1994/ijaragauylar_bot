from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from nihol.config import get_env

_env = get_env()

engine = create_async_engine(
    _env.database_url,
    pool_size=_env.db_pool_size,
    max_overflow=_env.db_max_overflow,
    pool_pre_ping=True,
    pool_timeout=5,  # ulanish bo'lmasa 30 s osilib qolmasdan tez xato qaytaradi
    pool_recycle=1800,
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency."""
    async with SessionLocal() as session:
        yield session
