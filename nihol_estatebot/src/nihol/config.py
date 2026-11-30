"""Faqat ishga tushirish uchun kerak bo'lgan sozlamalar (.env).

Qolgan barcha sozlamalar (bot token, kanal, post jadvali, KPI, media limitlari ...)
bazada saqlanadi va admin paneldan o'zgartiriladi — services/settings.py ga qarang.
"""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://nihol:nihol@localhost:5432/nihol"
    redis_url: str = "redis://localhost:6379/0"

    # Maxfiy kalitlarni shifrlash va sessiya cookie uchun. `python -m nihol.cli genkey` bilan yarating.
    secret_key: str = "change-me"

    # Bot token birinchi ishga tushirishda .env dan olinadi, keyin admin paneldan boshqariladi.
    bot_token: str = ""

    base_url: str = "http://localhost:8000"
    media_root: Path = Path("/data/media")
    timezone: str = "Asia/Tashkent"

    db_pool_size: int = 10
    db_max_overflow: int = 5
    debug: bool = False


@lru_cache
def get_env() -> Env:
    return Env()
