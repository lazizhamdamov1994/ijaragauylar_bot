"""Kesh, navbatlar va jarayonlar orasidagi signallar — Redis'siz, shu bazaning o'zida.

Ikki jadval ishlatiladi (models.KV va models.Job):
  kv   — muddatli kalit-qiymat: rate limit, "bir marta bajarilsin" bayroqlari, katalog versiyasi, bot FSM holati;
  jobs — fon navbati: media qayta ishlash, Telegram xabarlari, webhooklar (worker o'qiydi).

Barcha so'rovlar ON CONFLICT ... RETURNING bilan yozilgan — SQLite (3.35+) va PostgreSQL'da bir xil ishlaydi.
Har bir amal o'zining qisqa tranzaksiyasida bajariladi va yozuvdan boshlanadi: SQLite'da qulf darhol olinadi,
band bo'lsa busy_timeout bo'yicha kutadi (xato bermaydi).
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

import orjson
from sqlalchemy import text

from nihol.db import engine

# Navbat va signal nomlari bir joyda
Q_MEDIA = "media"            # qayta ishlanadigan media id lari
Q_NOTIFY = "notify"          # Telegramga yuboriladigan bildirishnomalar
Q_WEBHOOK = "webhook"        # tashqi tizimlarga yuboriladigan hodisalar (API)
Q_CHANNEL = "channel"        # kanaldagi postni tahrirlash (masalan "SOTILDI")
CATALOG_VERSION = "catalog:v"  # e'lonlar o'zgarsa oshiriladi -> sayt keshi yangilanadi
SIGNAL_PREFIX = "signal:"      # masalan signal:restart:bot


def _now() -> float:
    return time.time()


# ---------------- Kalit-qiymat ----------------

async def kv_get(key: str) -> str | None:
    async with engine.connect() as c:
        row = (await c.execute(
            text("SELECT value FROM kv WHERE key = :k AND (expires_at IS NULL OR expires_at > :now)"),
            {"k": key, "now": _now()},
        )).first()
    return row[0] if row else None


async def kv_get_num(key: str) -> int:
    async with engine.connect() as c:
        row = (await c.execute(
            text("SELECT num FROM kv WHERE key = :k AND (expires_at IS NULL OR expires_at > :now)"),
            {"k": key, "now": _now()},
        )).first()
    return int(row[0]) if row else 0


async def kv_set(key: str, value: str | None, ttl: float | None = None, nx: bool = False) -> bool:
    """Qiymat yozadi. nx=True — faqat kalit yo'q (yoki muddati o'tgan) bo'lsa; yozilsa True qaytaradi."""
    exp = _now() + ttl if ttl else None
    where = " WHERE kv.expires_at IS NOT NULL AND kv.expires_at <= :now" if nx else ""
    async with engine.begin() as c:
        row = (await c.execute(text(
            "INSERT INTO kv (key, value, num, expires_at) VALUES (:k, :v, 0, :exp) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value, num = 0, expires_at = excluded.expires_at"
            + where + " RETURNING key"), {"k": key, "v": value, "exp": exp, "now": _now()})).first()
    return row is not None


async def once(key: str, ttl: float) -> bool:
    """Shu kalit bilan ish `ttl` soniya ichida faqat bir marta bajarilsin (birinchi chaqiruv True oladi)."""
    return await kv_set(key, "1", ttl=ttl, nx=True)


async def kv_incr(key: str, ttl: float | None = None, by: int = 1) -> int:
    """Hisoblagichni oshiradi. ttl — birinchi oshirishda o'rnatiladi (rate limit oynasi)."""
    now = _now()
    exp = now + ttl if ttl else None
    async with engine.begin() as c:
        row = (await c.execute(text(
            "INSERT INTO kv (key, value, num, expires_at) VALUES (:k, NULL, :by, :exp) "
            "ON CONFLICT (key) DO UPDATE SET "
            "num = CASE WHEN kv.expires_at IS NOT NULL AND kv.expires_at <= :now THEN :by ELSE kv.num + :by END, "
            "expires_at = CASE WHEN kv.expires_at IS NOT NULL AND kv.expires_at <= :now THEN excluded.expires_at "
            "ELSE COALESCE(kv.expires_at, excluded.expires_at) END "
            "RETURNING num"), {"k": key, "by": by, "exp": exp, "now": now})).first()
    return int(row[0])


async def kv_delete(*keys: str) -> None:
    if not keys:
        return
    async with engine.begin() as c:
        for k in keys:
            await c.execute(text("DELETE FROM kv WHERE key = :k"), {"k": k})


async def kv_delete_prefix(prefix: str) -> None:
    async with engine.begin() as c:
        await c.execute(text("DELETE FROM kv WHERE substr(key, 1, :n) = :p"), {"p": prefix, "n": len(prefix)})


async def kv_cleanup() -> int:
    """Muddati o'tgan kalitlarni o'chiradi (worker vaqti-vaqti bilan chaqiradi)."""
    async with engine.begin() as c:
        res = await c.execute(text("DELETE FROM kv WHERE expires_at IS NOT NULL AND expires_at <= :now"),
                              {"now": _now()})
    return res.rowcount or 0


async def cache_get(key: str) -> Any | None:
    raw = await kv_get(f"cache:{key}")
    return orjson.loads(raw) if raw else None


async def cache_set(key: str, value: Any, ttl: int = 60) -> None:
    await kv_set(f"cache:{key}", orjson.dumps(value).decode(), ttl=ttl)


# ---------------- Katalog versiyasi (sayt keshi) ----------------

_ver_cache: tuple[float, int] = (0.0, 0)


async def catalog_version() -> int:
    """Har so'rovda bazaga bormaslik uchun jarayon ichida 1 soniya eslab qolinadi."""
    global _ver_cache
    at, v = _ver_cache
    if time.monotonic() - at < 1.0:
        return v
    v = await kv_get_num(CATALOG_VERSION)
    _ver_cache = (time.monotonic(), v)
    return v


async def bump_catalog() -> None:
    """E'lon qo'shilsa/o'zgarsa chaqiriladi: barcha katalog keshlari eskiradi."""
    global _ver_cache
    await kv_incr(CATALOG_VERSION)
    _ver_cache = (0.0, 0)


# ---------------- Navbat ----------------

async def enqueue(queue: str, payload: dict, delay: float = 0) -> None:
    now = _now()
    async with engine.begin() as c:
        await c.execute(text(
            "INSERT INTO jobs (queue, payload, available_at, attempts, created_at) VALUES (:q, :p, :a, 0, :n)"),
            {"q": queue, "p": orjson.dumps(payload).decode(), "a": now + delay, "n": now})


async def dequeue(queue: str, timeout: float = 10, poll: float = 0.5) -> dict | None:
    """Navbatdan bitta vazifani oladi (atomik: DELETE ... RETURNING). Bo'sh bo'lsa `timeout` gacha kutadi."""
    deadline = time.monotonic() + timeout
    while True:
        async with engine.begin() as c:
            row = (await c.execute(text(
                "DELETE FROM jobs WHERE id = (SELECT id FROM jobs WHERE queue = :q AND available_at <= :now "
                "ORDER BY id LIMIT 1) RETURNING payload, attempts"), {"q": queue, "now": _now()})).first()
        if row:
            data = orjson.loads(row[0])
            data["_attempts"] = row[1]
            return data
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(poll)


async def retry_later(queue: str, payload: dict, delay: float) -> None:
    """Vazifani keyinroq qayta urinish uchun navbatga qaytaradi."""
    attempts = int(payload.pop("_attempts", 0)) + 1
    now = _now()
    async with engine.begin() as c:
        await c.execute(text(
            "INSERT INTO jobs (queue, payload, available_at, attempts, created_at) VALUES (:q, :p, :a, :t, :n)"),
            {"q": queue, "p": orjson.dumps(payload).decode(), "a": now + delay, "t": attempts, "n": now})


async def queue_sizes() -> dict[str, int]:
    async with engine.connect() as c:
        rows = (await c.execute(text("SELECT queue, COUNT(*) FROM jobs GROUP BY queue"))).all()
    return {q: n for q, n in rows}


async def notify(text_: str, chat_id: int | str | None = None, **extra: Any) -> None:
    """Telegram xabarini worker orqali yuborish (chat_id=None -> admin chat).

    `to` — chat turi: "admin" (standart), "moderation", "leads", "reports" — sozlamalardagi guruh ID'lari.
    """
    await enqueue(Q_NOTIFY, {"text": text_, "chat_id": chat_id, **extra})


# ---------------- Jarayonlar orasidagi signallar ----------------

async def signal(name: str) -> None:
    """Masalan signal("restart:bot") — bot buni bir necha soniyada sezadi va qayta ishga tushadi."""
    await kv_set(SIGNAL_PREFIX + name, str(_now()))


async def signal_value(name: str) -> str | None:
    return await kv_get(SIGNAL_PREFIX + name)


async def heartbeat(service: str) -> None:
    """Servis tirikligini bildiradi (admin paneldagi "Tizim holati" sahifasi uchun)."""
    await kv_set(f"heartbeat:{service}", str(_now()), ttl=600)


async def ping() -> bool:
    async with engine.connect() as c:
        await c.execute(text("SELECT 1"))
    return True
