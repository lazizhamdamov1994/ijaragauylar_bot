"""Redis: kesh, navbatlar va jarayonlar orasidagi signallar."""
from typing import Any

import orjson
from redis.asyncio import Redis

from nihol.config import get_env

redis: Redis = Redis.from_url(get_env().redis_url, decode_responses=False)

# Navbat va kanal nomlari bir joyda
Q_MEDIA = "nihol:q:media"          # qayta ishlanadigan media id lari
Q_NOTIFY = "nihol:q:notify"        # Telegramga yuboriladigan bildirishnomalar
CH_SETTINGS = "nihol:settings"     # sozlama o'zgarganda signal
CATALOG_VERSION = "nihol:catalog:v"  # e'lonlar o'zgarsa oshiriladi -> kesh yangilanadi


async def cache_get(key: str) -> Any | None:
    raw = await redis.get(key)
    return orjson.loads(raw) if raw else None


async def cache_set(key: str, value: Any, ttl: int = 60) -> None:
    await redis.set(key, orjson.dumps(value), ex=ttl)


async def catalog_version() -> int:
    v = await redis.get(CATALOG_VERSION)
    return int(v or 0)


async def bump_catalog() -> None:
    """E'lon qo'shilsa/o'zgarsa chaqiriladi: barcha katalog keshlari eskiradi."""
    await redis.incr(CATALOG_VERSION)


async def enqueue(queue: str, payload: dict) -> None:
    await redis.rpush(queue, orjson.dumps(payload))


async def notify(text: str, chat_id: int | str | None = None, **extra: Any) -> None:
    """Telegram xabarini worker orqali yuborish (chat_id=None -> admin chat)."""
    await enqueue(Q_NOTIFY, {"text": text, "chat_id": chat_id, **extra})
