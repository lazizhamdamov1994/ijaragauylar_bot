"""Boshqaruv buyruqlari.

  python -m nihol.cli genkey                      # SECRET_KEY yaratish
  python -m nihol.cli create-admin LOGIN "Ism"    # admin yaratish (parol so'raladi)
  python -m nihol.cli ensure-admin                # admin bo'lmasa so'rab yaratadi (run.py chaqiradi)
  python -m nihol.cli demo                        # sinov uchun 24 ta namunaviy e'lon
  python -m nihol.cli backup                      # bazaning zaxira nusxasi: data/backups/ (14 kun saqlanadi)
"""
from __future__ import annotations

import asyncio
import getpass
import random
import secrets
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from nihol.cache import bump_catalog
from nihol.config import get_env
from nihol.db import engine, session_scope
from nihol.models import Agent, Property
from nihol.services.auth import hash_password
from nihol.services.settings import TASHKENT_DISTRICTS


async def create_admin(login: str, name: str) -> None:
    pw = getpass.getpass("Parol: ")
    if len(pw) < 8:
        sys.exit("Parol kamida 8 belgi bo'lsin")
    async with session_scope() as s:
        a = Agent(full_name=name, login=login, password_hash=hash_password(pw))
        a.set_role("director")
        s.add(a)
    print(f"Admin (rahbar) yaratildi: {login}")


async def ensure_admin() -> None:
    async with session_scope() as s:
        n = (await s.execute(select(func.count(Agent.id)).where(Agent.is_admin.is_(True)))).scalar_one()
    if n:
        return
    if not sys.stdin.isatty():
        print("Admin yo'q. Yaratish:  python -m nihol.cli create-admin admin \"Ism Familiya\"")
        return
    print("\nBirinchi ishga tushirish: admin panel uchun foydalanuvchi yarating.")
    login = input("Login [admin]: ").strip() or "admin"
    name = input("Ism Familiya [Rahbar]: ").strip() or "Rahbar"
    while True:
        pw = getpass.getpass("Parol (kamida 8 belgi): ")
        if len(pw) >= 8 and pw == getpass.getpass("Parolni takrorlang: "):
            break
        print("Parollar mos emas yoki juda qisqa, qayta kiriting.")
    async with session_scope() as s:
        a = Agent(full_name=name, login=login, password_hash=hash_password(pw))
        a.set_role("director")
        s.add(a)
    print(f"✓ Admin (rahbar) yaratildi: {login}")


def backup() -> None:
    """SQLite'ning o'z backup API'si: ishlab turgan bazadan ham izchil (consistent) nusxa oladi."""
    import sqlite3
    from datetime import datetime as dt

    env = get_env()
    if not env.is_sqlite:
        sys.exit("PostgreSQL uchun pg_dump ishlating")
    src_path = env.database_url.split(":///", 1)[1]
    env.backup_dir.mkdir(parents=True, exist_ok=True)
    target = env.backup_dir / f"nihol_{dt.now():%Y%m%d_%H%M}.db"
    src, dst = sqlite3.connect(src_path), sqlite3.connect(target)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    cutoff = dt.now().timestamp() - 14 * 86400
    for old in env.backup_dir.glob("nihol_*.db"):
        if old.stat().st_mtime < cutoff:
            old.unlink()
    print(f"✓ Zaxira: {target} ({target.stat().st_size / 1e6:.1f} MB)")


async def demo() -> None:
    rnd = random.Random(7)
    conditions = ["Evro ta'mir", "Yaxshi", "O'rtacha", "Ta'mir talab", "Karobka"]
    landmarks = ["Metro yaqinida", "Bozor yonida", "Maktab va bog'cha yaqin", "Bosh yo'l bo'yida", "Park yonida"]
    async with session_scope() as s:
        for i in range(24):
            rent = i % 3 == 2  # har uchinchi e'lon — ijara
            kinds = ["apartment"] * 4 + ["house", "commercial"] if rent else ["apartment"] * 3 + ["house", "land", "commercial"]
            t = rnd.choice(kinds)
            rooms = rnd.randint(1, 5) if t in ("apartment", "house") else None
            area = round(rnd.uniform(35, 140), 1) if t != "land" else None
            floors = rnd.randint(4, 16) if t == "apartment" else None
            s.add(Property(
                status=rnd.choice(["published"] * 5 + ["reserved"]),
                prop_type=t, district=rnd.choice(TASHKENT_DISTRICTS), landmark=rnd.choice(landmarks),
                rooms=rooms, area_m2=area, land_sotix=round(rnd.uniform(3, 12), 1) if t in ("house", "land") else None,
                floor=rnd.randint(1, floors) if floors else None, floors_total=floors,
                is_new_building=rnd.choice([True, False]) if t == "apartment" else None,
                condition=rnd.choice(conditions) if t != "land" else None,
                deal="rent" if rent else "sale",
                price_usd=rnd.randrange(250, 2500, 50) if rent else rnd.randrange(32_000, 260_000, 500),
                mortgage=not rent and rnd.random() < .4, furnished=rnd.random() < .6 if t != "land" else None,
                deposit_usd=rnd.choice([0, 300, 500]) if rent else None, min_term_months=rnd.choice([3, 6, 12]) if rent else None,
                utilities_included=rnd.random() < .3 if rent else None, pets_allowed=rnd.random() < .3 if rent else None,
                title=f"Namunaviy e'lon {i + 1}",
                description="Yorug', issiq va shinam xonadon. Hujjatlari tayyor.\nKo'rishga oldindan yoziling.",
                lat=41.29 + rnd.uniform(-.06, .06), lng=69.24 + rnd.uniform(-.08, .08),
                published_at=datetime.now(UTC) - timedelta(hours=i * 7),
            ))
    await bump_catalog()
    print("24 ta namunaviy e'lon qo'shildi")


def main() -> None:
    cmd = sys.argv[1:2] or ["help"]
    if cmd[0] == "genkey":
        print(secrets.token_urlsafe(48))
        return
    if cmd[0] == "backup":
        backup()
        return
    if cmd[0] == "create-admin" and len(sys.argv) >= 4:
        coro = create_admin(sys.argv[2], sys.argv[3])
    elif cmd[0] == "ensure-admin":
        coro = ensure_admin()
    elif cmd[0] == "demo":
        coro = demo()
    else:
        print(__doc__)
        return

    async def run():
        try:
            await coro
        finally:
            await engine.dispose()
    asyncio.run(run())


if __name__ == "__main__":
    main()
