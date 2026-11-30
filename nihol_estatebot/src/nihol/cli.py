"""Boshqaruv buyruqlari.

  python -m nihol.cli genkey                      # SECRET_KEY yaratish
  python -m nihol.cli create-admin LOGIN "Ism"    # birinchi admin (parol so'raladi)
  python -m nihol.cli demo                        # sinov uchun 24 ta namunaviy e'lon
"""
from __future__ import annotations

import asyncio
import getpass
import random
import secrets
import sys
from datetime import datetime, timedelta, timezone

from nihol.cache import bump_catalog
from nihol.db import engine, session_scope
from nihol.models import Agent, Property
from nihol.services.auth import hash_password
from nihol.services.settings import TASHKENT_DISTRICTS


async def create_admin(login: str, name: str) -> None:
    pw = getpass.getpass("Parol: ")
    if len(pw) < 8:
        sys.exit("Parol kamida 8 belgi bo'lsin")
    async with session_scope() as s:
        s.add(Agent(full_name=name, login=login, password_hash=hash_password(pw), is_admin=True))
    print(f"Admin yaratildi: {login}")


async def demo() -> None:
    rnd = random.Random(7)
    conditions = ["Evro ta'mir", "Yaxshi", "O'rtacha", "Ta'mir talab", "Karobka"]
    landmarks = ["Metro yaqinida", "Bozor yonida", "Maktab va bog'cha yaqin", "Bosh yo'l bo'yida", "Park yonida"]
    async with session_scope() as s:
        for i in range(24):
            t = rnd.choice(["apartment"] * 3 + ["house", "land", "commercial"])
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
                price_usd=rnd.randrange(32_000, 260_000, 500), mortgage=rnd.random() < .4,
                title=f"Namunaviy e'lon {i + 1}",
                description="Yorug', issiq va shinam xonadon. Hujjatlari tayyor.\nKo'rishga oldindan yoziling.",
                lat=41.29 + rnd.uniform(-.06, .06), lng=69.24 + rnd.uniform(-.08, .08),
                published_at=datetime.now(timezone.utc) - timedelta(hours=i * 7),
            ))
    await bump_catalog()
    print("24 ta namunaviy e'lon qo'shildi")


def main() -> None:
    cmd = sys.argv[1:2] or ["help"]
    if cmd[0] == "genkey":
        print(secrets.token_urlsafe(48))
        return
    if cmd[0] == "create-admin" and len(sys.argv) >= 4:
        coro = create_admin(sys.argv[2], sys.argv[3])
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
