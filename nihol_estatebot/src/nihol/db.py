"""Baza ulanishi. Standart: SQLite (WAL rejimi), xohlansa PostgreSQL.

SQLite sozlamalari bir necha jarayon (sayt, bot, worker) bitta faylni xavfsiz baham ko'rishi uchun:
  * WAL — o'quvchilar yozuvchini kutmaydi, yozuvchi o'quvchilarni to'xtatmaydi;
  * busy_timeout — fayl band bo'lsa xato bermasdan 15 soniyagacha navbat kutadi;
  * synchronous=NORMAL — WAL bilan xavfsiz va diskka kamroq yozadi.
"""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from nihol.config import get_env

_env = get_env()

if _env.is_sqlite:
    db_file = _env.database_url.split(":///", 1)[1]
    Path(db_file).parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(
        _env.database_url,
        pool_size=_env.db_pool_size,
        max_overflow=_env.db_max_overflow,
        pool_timeout=15,
        connect_args={"timeout": 15},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _record) -> None:
        cur = dbapi_conn.cursor()
        for pragma in (
            "journal_mode=WAL",
            "synchronous=NORMAL",
            "foreign_keys=ON",
            "busy_timeout=15000",
            "temp_store=MEMORY",
            "cache_size=-16000",      # ~16 MB sahifa keshi har ulanishga
            "mmap_size=134217728",    # 128 MB — o'qish tezroq
        ):
            cur.execute(f"PRAGMA {pragma}")
        cur.close()
else:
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
