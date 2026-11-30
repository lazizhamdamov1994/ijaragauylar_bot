"""Admin panel va sayt: rollar, xodimlar, sozlamalar, sahifalar (brauzersiz, ASGI orqali).

Ishga tushirish: PYTHONPATH=src python tests/test_admin_web.py
"""
import asyncio
import re

import httpx
from sqlalchemy import delete, select

from nihol.db import engine, session_scope
from nihol.models import Agent, Lead, Property, Task, Viewing
from nihol.services.auth import hash_password
from nihol.web.app import app

PASSWORD = "parol12345"


def csrf_of(html: str) -> str:
    m = re.search(r'name="csrf" value="([^"]+)"', html)
    assert m, "csrf topilmadi"
    return m.group(1)


async def login(c: httpx.AsyncClient, login_: str) -> None:
    r = await c.post("/admin/login", data={"login": login_, "password": PASSWORD})
    assert r.status_code == 303 and r.headers["location"] == "/admin", (r.status_code, r.text[:300])


async def main():
    async with session_scope() as s:
        await s.execute(delete(Agent).where(Agent.login.in_(["t_boss", "t_mod", "t_new"])))
        for login_, role in (("t_boss", "director"), ("t_mod", "moderator")):
            a = Agent(full_name=f"Test {role}", login=login_, password_hash=hash_password(PASSWORD))
            a.set_role(role)
            s.add(a)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as boss, \
            httpx.AsyncClient(transport=transport, base_url="http://test") as mod:
        # 1) Ommaviy sahifalar
        for url in ("/", "/uylar", "/sotmoqchiman", "/sitemap.xml", "/robots.txt", "/health"):
            r = await boss.get(url)
            assert r.status_code == 200, (url, r.status_code)
        assert (await boss.get("/admin")).status_code == 303  # kirmasdan
        print("✓ sayt sahifalari ochiladi, admin panel kirishsiz yopiq")

        # 2) Rollar bo'yicha kirish
        await login(boss, "t_boss")
        await login(mod, "t_mod")
        for url in ("/admin", "/admin/leads", "/admin/properties", "/admin/agents", "/admin/settings"):
            assert (await boss.get(url)).status_code == 200, url
        for url in ("/admin", "/admin/leads", "/admin/properties"):
            assert (await mod.get(url)).status_code == 200, url
        for url in ("/admin/agents", "/admin/settings"):
            assert (await mod.get(url)).status_code == 403, url
        assert 'href="/admin/settings"' not in (await mod.get("/admin")).text
        print("✓ rollar: rahbar hamma bo'limga, moderator sozlamalar va xodimlarga kira olmaydi")

        # 3) Xodim qo'shish -> taklif havolasi
        page = (await boss.get("/admin/agents")).text
        r = await boss.post("/admin/agents", data={
            "csrf": csrf_of(page), "full_name": "Yangi agent", "role": "agent", "login": "t_new",
            "is_active": "on", "target_leads": "20", "target_deals": "3"})
        assert r.status_code == 303, r.text[:300]
        async with session_scope() as s:
            new = (await s.execute(select(Agent).where(Agent.login == "t_new"))).scalars().first()
        assert new.role == "agent" and not new.is_admin and new.invite_code and new.target_leads == 20
        page = (await boss.get("/admin/agents")).text
        assert f"staff_{new.invite_code}" in page, "taklif havolasi ko'rinmadi"
        r = await boss.post("/admin/agents", data={"csrf": "noto'g'ri", "full_name": "X"})
        assert r.status_code == 400
        print("✓ xodim qo'shildi, taklif havolasi chiqdi, CSRF himoyasi ishlaydi")

        # 4) Sozlamalar va ulanishlarni tekshirish (Telegram'siz — xato chiroyli ko'rsatiladi)
        page = (await boss.get("/admin/settings")).text
        assert "Moderatsiya guruhi" in page and "Ijara kanali" in page
        r = await boss.post("/admin/settings/check", data={"csrf": csrf_of(page)})
        assert r.status_code == 200 and "Bot token" in r.text, r.text[:300]
        print("✓ sozlamalar: yangi guruh maydonlari, «Ulanishlarni tekshirish» hisobot qaytardi")

        # 5) CRM: lid kartochkasi, keyingi qadam, izoh, ko'rsatuv, topshiriq, tahlil
        async with session_scope() as s:
            prop = (await s.execute(select(Property).where(Property.status == "published"))).unique().scalars().first()
            lead = Lead(phone="+998977776655", name="Web mijoz", source="site", property_id=prop.id)
            s.add(lead)
        page = (await boss.get(f"/admin/leads/{lead.id}")).text
        assert "Keyingi qadam belgilanmagan" in page and "Web mijoz" in page
        tok = csrf_of(page)
        for url, data in [
            (f"/admin/leads/{lead.id}/next", {"text": "Qayta qo'ng'iroq", "at": "2030-01-05T10:30"}),
            (f"/admin/leads/{lead.id}/event", {"text": "Byudjeti 70 ming", "type": "call"}),
            (f"/admin/leads/{lead.id}/viewing", {"property_id": str(prop.id), "at": "2030-01-06T15:00"}),
            (f"/admin/leads/{lead.id}", {"stage": "negotiation", "budget": "70000", "agent_id": ""}),
            ("/admin/tasks", {"title": "Hujjatlarni tekshirish", "due_at": "2030-01-07T12:00", "priority": "urgent",
                              "lead_id": str(lead.id)}),
        ]:
            r = await boss.post(url, data={"csrf": tok, **data})
            assert r.status_code == 303, (url, r.status_code, r.text[:300])
        async with session_scope() as s:
            lead = await s.get(Lead, lead.id)
            task = (await s.execute(select(Task).where(Task.lead_id == lead.id))).unique().scalars().first()
            views = (await s.execute(select(Viewing).where(Viewing.lead_id == lead.id))).scalars().all()
        assert lead.next_action_at.hour == 5 and lead.next_action_at.minute == 30  # 10:30 Toshkent = 05:30 UTC
        assert lead.stage == "negotiation" and lead.budget_usd == 70000 and lead.first_contact_at
        assert task.priority == "urgent" and len(views) == 1
        page = (await boss.get(f"/admin/leads/{lead.id}")).text
        assert "Byudjeti 70 ming" in page and "Hujjatlarni tekshirish" in page and "Qayta qo&#39;ng&#39;iroq" in page
        r = await mod.post(f"/admin/tasks/{task.id}", data={"csrf": csrf_of((await mod.get('/admin/tasks')).text), "status": "done"})
        assert r.status_code == 403  # moderator boshqaning topshirig'ini yopolmaydi
        r = await boss.post(f"/admin/tasks/{task.id}", data={"csrf": tok, "status": "done", "result": "Tayyor"})
        assert r.status_code == 303
        for url in ("/admin", "/admin/leads?f=overdue", "/admin/leads?sort=score&q=998", "/admin/tasks?v=all",
                    "/admin/tasks?v=overdue", "/admin/analytics", "/admin/analytics?p=90d", "/admin/analytics?p=prev"):
            r = await boss.get(url)
            assert r.status_code == 200, (url, r.status_code)
        assert "KPI reytingi" in (await boss.get("/admin/analytics")).text
        print("✓ CRM panel: lid kartochkasi, keyingi qadam, izoh, ko'rsatuv, topshiriq, dashboard va tahlil ishlaydi")

    async with session_scope() as s:
        await s.execute(delete(Agent).where(Agent.login.in_(["t_boss", "t_mod", "t_new"])))
    await engine.dispose()


asyncio.run(main())
