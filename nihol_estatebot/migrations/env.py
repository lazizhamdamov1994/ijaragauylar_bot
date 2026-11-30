import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from nihol.config import get_env
from nihol.db import engine as app_engine  # SQLite PRAGMA lar shu yerda ulanadi
from nihol.models import Base, UTCDateTime

target_metadata = Base.metadata


def render_item(type_, obj, autogen_context):
    """Migratsiya fayllarida maxsus tur o'rniga oddiy sa.DateTime yoziladi (fayl mustaqil bo'lsin)."""
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def do_run(connection):
    context.configure(
        connection=connection, target_metadata=target_metadata, compare_type=True,
        render_as_batch=True,  # SQLite ustunni o'zgartira olmaydi — Alembic jadvalni qayta quradi
        render_item=render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_online():
    engine = app_engine if get_env().is_sqlite else create_async_engine(get_env().database_url)
    async with engine.connect() as conn:
        await conn.run_sync(do_run)
    await engine.dispose()


asyncio.run(run_online())
