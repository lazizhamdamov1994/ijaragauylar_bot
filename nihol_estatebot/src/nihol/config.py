"""Faqat ishga tushirish uchun kerak bo'lgan sozlamalar (.env).

Qolgan barcha sozlamalar (bot token, kanal, post jadvali, KPI, media limitlari ...)
bazada saqlanadi va admin paneldan o'zgartiriladi — services/settings.py ga qarang.

Loyiha "o'zi bilan olib yuriladigan": baza (SQLite) va media standart holatda loyiha ichidagi
`data/` papkasida turadi. Loyiha papkasini ko'chirsangiz — hamma narsa birga ko'chadi.
"""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]  # loyiha papkasi (src/ ning ota papkasi)
DATA = ROOT / "data"


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # SQLite fayli (standart). PostgreSQL kerak bo'lsa: postgresql+asyncpg://... (asyncpg o'rnatiladi)
    database_url: str = f"sqlite+aiosqlite:///{(DATA / 'nihol.db').as_posix()}"

    # Maxfiy kalitlarni shifrlash va sessiya cookie uchun. `python -m nihol.cli genkey` bilan yarating.
    secret_key: str = "change-me"

    # Bot token birinchi ishga tushirishda .env dan olinadi, keyin admin paneldan boshqariladi.
    bot_token: str = ""

    base_url: str = "http://localhost:8000"
    media_root: Path = DATA / "media"
    backup_dir: Path = DATA / "backups"
    timezone: str = "Asia/Tashkent"

    db_pool_size: int = 10
    db_max_overflow: int = 5
    debug: bool = False

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_env() -> Env:
    return Env()
