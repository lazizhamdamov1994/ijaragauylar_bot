"""Bot + worker oqimini Telegram serverisiz sinash (soxta sessiya so'rovlarni yozib oladi).

Ishga tushirish: PYTHONPATH=src python tests/test_bot_flow.py   (alohida servis kerak emas: baza SQLite)
"""
import asyncio
import io
import itertools
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import orjson
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageCaption,
    EditMessageReplyMarkup,
    EditMessageText,
    GetChatMember,
    GetFile,
    GetMe,
    SendMediaGroup,
    SendMessage,
    SendPhoto,
    SetMyCommands,
)
from aiogram.types import Chat, ChatMemberMember, File, Message, PhotoSize, Update
from aiogram.types import User as TgUser
from PIL import Image
from sqlalchemy import delete, func, select

from nihol.bot.common import ContextMiddleware
from nihol.bot.handlers import agent as agent_h
from nihol.bot.handlers import client as client_h
from nihol.bot.handlers import setup as setup_h
from nihol.bot.storage import KVStorage
from nihol.cache import Q_MEDIA, Q_NOTIFY, kv_delete_prefix, queue_sizes
from nihol.db import engine, session_scope
from nihol.models import Agent, ChannelPost, Job, Lead, Property, PropertyMedia, SavedSearch, Viewing
from nihol.services import settings as st
from nihol.services.leads import month_bounds
from nihol.worker import main as worker

ids = itertools.count(1000)
SENT: list = []


def jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (1600, 1200), (120, 160, 200)).save(buf, "JPEG")
    return buf.getvalue()


class FakeSession(BaseSession):
    async def close(self):
        pass

    async def make_request(self, bot, method, timeout=None):
        SENT.append(method)
        chat = Chat(id=getattr(method, "chat_id", 1) if isinstance(getattr(method, "chat_id", 1), int) else -100, type="private")
        if isinstance(method, GetMe):
            return TgUser(id=42, is_bot=True, first_name="Nihol", username="nihol_estatebot")
        if isinstance(method, (SendMessage, EditMessageText, EditMessageReplyMarkup, EditMessageCaption)):
            return Message(message_id=next(ids), date=datetime.now(), chat=chat, text="ok")
        if isinstance(method, SendPhoto):
            return Message(message_id=next(ids), date=datetime.now(), chat=chat,
                           photo=[PhotoSize(file_id=f"wm_{next(ids)}", file_unique_id="u", width=1, height=1)])
        if isinstance(method, SendMediaGroup):
            return [Message(message_id=next(ids), date=datetime.now(), chat=chat,
                            photo=[PhotoSize(file_id=f"wm_{next(ids)}", file_unique_id="u", width=1, height=1)])
                    for _ in method.media]
        if isinstance(method, GetFile):
            return File(file_id=method.file_id, file_unique_id="u", file_path=f"photos/{method.file_id}.jpg")
        if isinstance(method, (AnswerCallbackQuery, SetMyCommands)):
            return True
        if isinstance(method, GetChatMember):
            return ChatMemberMember(user=TgUser(id=42, is_bot=True, first_name="Nihol"))
        raise AssertionError(f"kutilmagan so'rov: {type(method).__name__}")

    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        yield jpeg()


def user(uid, name="Test"):
    return {"id": uid, "is_bot": False, "first_name": name}


def msg_update(uid, text=None, **extra):
    m = {"message_id": next(ids), "date": int(datetime.now().timestamp()), "chat": {"id": uid, "type": "private"},
         "from": user(uid)}
    if text is not None:
        m["text"] = text
        if text.startswith("/"):
            m["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    m.update(extra)
    return Update(update_id=next(ids), message=m)


def cb_update(uid, data):
    return Update(update_id=next(ids), callback_query={
        "id": str(next(ids)), "from": user(uid), "chat_instance": "x", "data": data,
        "message": {"message_id": next(ids), "date": int(datetime.now().timestamp()),
                    "chat": {"id": uid, "type": "private"}, "text": "x"}})


def texts(chat_id):
    return [(getattr(m, "text", None) or getattr(m, "caption", None) or "") for m in SENT if str(getattr(m, "chat_id", None)) == str(chat_id)
            and isinstance(m, (SendMessage, SendPhoto, EditMessageText))]


async def main():
    AGENT, ADMIN, CLIENT, ADMIN_CHAT = 5001, 5002, 5003, -100777
    now = datetime.now(ZoneInfo("Asia/Tashkent"))
    await st.save({"moderation_chat_id": "", "leads_chat_id": ""})
    await st.save({"bot_token": "123:TEST", "admin_chat_id": str(ADMIN_CHAT), "channel_id": "@nihol_test",
                   "bot_username": "nihol_estatebot", "require_moderation": "on", "lead_assign_mode": "owner",
                   "post_times": f"{now:%H:%M}", "posts_per_slot": "50", "channel_autopost": "on"})

    from nihol.models import User as DbUser
    async with session_scope() as s:  # oldingi sinov qoldiqlarini tozalash
        await s.execute(delete(Agent).where(Agent.tg_id.in_([AGENT, ADMIN, 5010])))
        await s.execute(delete(DbUser).where(DbUser.tg_id.in_([AGENT, ADMIN, CLIENT])))
    from nihol.models import Webhook as Wh
    async with session_scope() as s:
        await s.execute(delete(Job))
        await s.execute(delete(Wh))
    await kv_delete_prefix("slot:")
    async with session_scope() as s:
        s.add(Agent(full_name="Sardor agent", tg_id=AGENT, target_leads=10, target_deals=2))
        s.add(Agent(full_name="Bosh admin TG", tg_id=ADMIN, is_admin=True))

    bot = Bot("123:TEST", session=FakeSession())
    worker._bot, worker._bot_token = bot, "123:TEST"
    dp = Dispatcher(storage=KVStorage())
    dp.update.outer_middleware(ContextMiddleware())
    dp.include_router(setup_h.router)
    dp.include_router(agent_h.router)
    dp.include_router(client_h.router)
    feed = lambda u: dp.feed_update(bot, u)  # noqa: E731

    # 1) Agent e'lon qo'shadi
    await feed(msg_update(AGENT, "/start"))
    assert any("Xush kelibsiz".lower() in t.lower() for t in texts(AGENT)), texts(AGENT)
    for u in [msg_update(AGENT, "➕ E'lon qo'shish"), cb_update(AGENT, "ad:deal:sale"), cb_update(AGENT, "ad:type:apartment"),
              cb_update(AGENT, "ad:d:Chilonzor"), cb_update(AGENT, "ad:r:3"), msg_update(AGENT, "75,5"),
              msg_update(AGENT, "4/9"), msg_update(AGENT, "85 000"), msg_update(AGENT, "Novza metrosi yonida"),
              msg_update(AGENT, "Evro ta'mir, hujjatlari tayyor"), msg_update(AGENT, "Akmal +998901112233")]:
        await feed(u)
    for i in range(3):
        await feed(msg_update(AGENT, photo=[{"file_id": f"orig_{i}", "file_unique_id": f"o{i}", "width": 1600, "height": 1200}]))
    await feed(cb_update(AGENT, "ad:media_done"))
    await feed(cb_update(AGENT, "ad:tg:mortgage"))
    await feed(cb_update(AGENT, "ad:save"))
    async with session_scope() as s:
        p = (await s.execute(select(Property).order_by(Property.id.desc()))).unique().scalars().first()
        if p.status != "moderation":
            print("\n".join(texts(AGENT)))
        assert p.status == "moderation" and p.rooms == 3 and p.area_m2 == 75.5 and p.floor == 4 and p.price_usd == 85000, p.__dict__
        assert p.mortgage and p.owner_phone == "+998901112233" and len(p.media) == 3
        pid = p.id
    print(f"✓ agent e'lon qo'shdi: #{pid}, holat=moderation, 3 rasm navbatda ({(await queue_sizes()).get(Q_MEDIA, 0)})")

    # 2) Worker rasmlarni qayta ishlaydi
    for _ in range(3):
        await worker.media_once()
    async with session_scope() as s:
        statuses = [m.status for m in (await s.execute(select(PropertyMedia).where(PropertyMedia.property_id == pid))).scalars()]
    assert statuses == ["ready"] * 3, statuses
    print("✓ worker: 3 rasm yuklab olindi, siqildi, watermark qo'yildi")

    # 3) Moderatsiya bildirishnomasi admin guruhga, admin tasdiqlaydi
    await worker.notify_once()
    assert any("Moderatsiya" in t for t in texts(ADMIN_CHAT)), texts(ADMIN_CHAT)
    await feed(cb_update(AGENT, f"mod:{pid}:ok"))  # oddiy agent tasdiqlay olmaydi
    async with session_scope() as s:
        assert (await s.get(Property, pid)).status == "moderation"
    await feed(cb_update(ADMIN, f"mod:{pid}:ok"))
    async with session_scope() as s:
        assert (await s.get(Property, pid)).status == "published"
    print("✓ moderatsiya: agent tasdiqlay olmadi, admin tasdiqladi -> sotuvda")

    # 4) Mijoz kanaldagi havola orqali keladi va ko'rishga yoziladi
    await feed(msg_update(CLIENT, f"/start obj_{pid}"))
    assert any(isinstance(m, SendPhoto) and m.chat_id == CLIENT for m in SENT), "kartochka yuborilmadi"
    day = (now + timedelta(days=1)).date().isoformat()
    await feed(cb_update(CLIENT, f"view:{pid}"))
    await feed(cb_update(CLIENT, f"vday:{day}"))
    await feed(cb_update(CLIENT, f"vtime:{day}T15:00"))
    await feed(msg_update(CLIENT, contact={"phone_number": "998935554433", "first_name": "Mijoz", "user_id": CLIENT}))
    async with session_scope() as s:
        lead = (await s.execute(select(Lead).order_by(Lead.id.desc()))).unique().scalars().first()
        agent_row = (await s.execute(select(Agent).where(Agent.tg_id == AGENT))).scalars().first()
        v = (await s.execute(select(Viewing).where(Viewing.lead_id == lead.id))).scalars().first()
    assert lead.phone == "+998935554433" and lead.property_id == pid and lead.agent_id == agent_row.id, lead.__dict__
    assert v and v.scheduled_at.astimezone(ZoneInfo("Asia/Tashkent")).hour == 15
    assert any("Yozildingiz" in t for t in texts(CLIENT))
    print(f"✓ mijoz ko'rishga yozildi: lid #{lead.id} e'lon egasi agentga biriktirildi, ko'rsatuv {day} 15:00")

    # 5) Lid bildirishnomasi agentga, agent "Bog'landim" bosadi
    while (await queue_sizes()).get(Q_NOTIFY):
        await worker.notify_once()
    assert any("Yangi lid" in t for t in texts(AGENT)), [(type(m).__name__, getattr(m, "chat_id", None), (getattr(m, "text", "") or "")[:40]) for m in SENT[-8:]]
    await feed(cb_update(AGENT, f"lead:{lead.id}:contacted"))
    async with session_scope() as s:
        l2 = await s.get(Lead, lead.id)
        assert l2.stage == "contacted" and l2.first_contact_at
    print("✓ agent lidni oldi va «Bog'landim» bosdi (javob tezligi KPI uchun vaqt yozildi)")

    # 6) Kanalga jadval bo'yicha post: 3 rasm -> albom, keyin tugmali matn alohida
    await worker.channel_once()
    albums = [m for m in SENT if isinstance(m, SendMediaGroup) and m.chat_id == "@nihol_test"]
    texts_ch = [m for m in SENT if isinstance(m, SendMessage) and m.chat_id == "@nihol_test"]
    assert albums and len(albums[-1].media) == 3 and texts_ch, "kanalga albom + matn chiqmadi"
    assert "Ko'rishga yozilish" in str(texts_ch[-1].reply_markup) and "SOTILADI" in texts_ch[-1].text
    async with session_scope() as s:
        p = await s.get(Property, pid)
        cpost = (await s.execute(select(ChannelPost).where(ChannelPost.property_id == pid))).scalars().first()
    assert p.post_count == 1 and cpost.mode == "text" and len(cpost.media_ids) == 3
    await worker.channel_once()  # shu slot ikkinchi marta ishlamasligi kerak
    assert len([m for m in SENT if isinstance(m, SendMediaGroup) and m.chat_id == "@nihol_test"]) == len(albums)
    print(f"✓ kanal: slot {now:%H:%M} da albom (3 rasm) + tugmali matn, slot takrorlanmadi")

    # 7) Qidiruv + obuna
    await feed(msg_update(CLIENT, "🔍 Qidiruv"))
    for d in ["sf:deal:sale", "sf:type:apartment", "sf:district:Chilonzor", "sf:rooms:3", "sf:price_max:100000", "sub:save"]:
        await feed(cb_update(CLIENT, d))
    async with session_scope() as s:
        assert (await s.execute(select(func.count(SavedSearch.id)))).scalar_one() == 1
    print("✓ qidiruv bosqichlari va obuna saqlandi")

    # 8) KPI va uy ishlari
    await feed(msg_update(AGENT, "📊 Mening KPI"))
    assert any("Lidlar" in t for t in texts(AGENT))
    await worker.house_once()
    print("✓ agent KPI xabari, worker uy ishlari xatosiz")

    # 9) Xodim taklif havolasi: Telegram ID o'zi biriktiriladi
    NEWBIE = 5010
    async with session_scope() as s:
        await s.execute(delete(Agent).where(Agent.full_name == "Yangi moderator"))
        newbie = Agent(full_name="Yangi moderator", invite_code="TESTCODE123")
        newbie.set_role("moderator")
        s.add(newbie)
    await feed(msg_update(NEWBIE, "/start staff_TESTCODE123"))
    async with session_scope() as s:
        nb = (await s.execute(select(Agent).where(Agent.full_name == "Yangi moderator"))).scalars().first()
    assert nb.tg_id == NEWBIE and nb.invite_code is None and nb.is_admin, nb.__dict__
    assert any("Xush kelibsiz" in t and "Moderator" in t for t in texts(NEWBIE)), texts(NEWBIE)
    await feed(msg_update(CLIENT, "/start staff_TESTCODE123"))  # ikkinchi marta ishlamasligi kerak
    assert any("eskirgan" in t for t in texts(CLIENT))
    print("✓ xodim taklif havolasi: moderator botga ulandi, havola bir martalik")

    # 10) Bot guruhga qo'shildi -> rahbarga tugmalar -> moderatsiya guruhi sifatida ulanadi
    MOD_CHAT = -100555
    async with session_scope() as s:
        boss = (await s.execute(select(Agent).where(Agent.tg_id == ADMIN))).scalars().first()
        boss.set_role("director")
    while (await queue_sizes()).get(Q_NOTIFY):
        await worker.notify_once()
    await feed(Update(update_id=next(ids), my_chat_member={
        "chat": {"id": MOD_CHAT, "type": "supergroup", "title": "Moderatorlar"}, "from": user(ADMIN),
        "date": int(datetime.now().timestamp()),
        "old_chat_member": {"status": "left", "user": {"id": 42, "is_bot": True, "first_name": "Nihol"}},
        "new_chat_member": {"status": "member", "user": {"id": 42, "is_bot": True, "first_name": "Nihol"}}}))
    await worker.notify_once()
    added = [m for m in SENT if isinstance(m, SendMessage) and "qo'shildi" in (m.text or "")]
    assert added and str(added[-1].chat_id) == str(ADMIN_CHAT) and "Moderatsiya" in str(added[-1].reply_markup), added
    await feed(cb_update(AGENT, f"cs:1:{MOD_CHAT}"))  # oddiy agent ulay olmaydi
    assert not await st.cfg("moderation_chat_id")
    await feed(cb_update(ADMIN, f"cs:1:{MOD_CHAT}"))
    assert str(await st.cfg("moderation_chat_id")) == str(MOD_CHAT), await st.cfg("moderation_chat_id")
    from nihol.cache import notify as q_notify
    await q_notify("Moderatsiya: test", to="moderation")
    await q_notify("Lid: test", to="leads")  # lidlar guruhi sozlanmagan -> admin guruhiga
    await worker.notify_once()
    await worker.notify_once()
    assert any("Moderatsiya: test" in t for t in texts(MOD_CHAT)) and any("Lid: test" in t for t in texts(ADMIN_CHAT))
    print("✓ guruh ulash: bot qo'shilganda tugmalar keldi, faqat rahbar uladi, xabarlar to'g'ri guruhga ketdi")

    # 11) Ijara e'loni: depozit, muddat, qulayliklar; ijara kanaliga chiqadi; qidiruvda ajraladi
    async with session_scope() as s:
        boss = (await s.execute(select(Agent).where(Agent.tg_id == ADMIN))).scalars().first()
        boss.set_role("director")
    await st.save({"channel_rent_id": "@nihol_ijara", "require_moderation": ""})
    for u in [msg_update(AGENT, "➕ E'lon qo'shish"), cb_update(AGENT, "ad:deal:rent"), cb_update(AGENT, "ad:type:apartment"),
              cb_update(AGENT, "ad:d:Yunusobod"), cb_update(AGENT, "ad:r:2"), msg_update(AGENT, "54"),
              msg_update(AGENT, "3/9"), msg_update(AGENT, "450"), msg_update(AGENT, "450 / 6"),
              msg_update(AGENT, "Megaplanet yonida"), msg_update(AGENT, "Yangi ta'mir, barcha jihozlar bor"),
              msg_update(AGENT, "-")]:
        await feed(u)
    await feed(msg_update(AGENT, photo=[{"file_id": "rent_0", "file_unique_id": "r0", "width": 1600, "height": 1200}]))
    await feed(cb_update(AGENT, "ad:media_done"))
    for k in ("furnished", "utilities_included"):
        await feed(cb_update(AGENT, f"ad:tg:{k}"))
    assert any("IJARAGA BERILADI" in t and "450 $ / oy" in t and "Depozit" in t for t in texts(AGENT)), texts(AGENT)[-2:]
    await feed(cb_update(AGENT, "ad:save"))
    async with session_scope() as s:
        r = (await s.execute(select(Property).order_by(Property.id.desc()))).unique().scalars().first()
    assert (r.deal, r.price_usd, r.deposit_usd, r.min_term_months, r.furnished, r.utilities_included, r.pets_allowed,
            r.mortgage, r.status) == ("rent", 450, 450, 6, True, True, False, False, "published"), r.__dict__
    await worker.media_once()
    slot_now = datetime.now(ZoneInfo("Asia/Tashkent"))
    await kv_delete_prefix("slot:")
    await st.save({"post_times": f"{slot_now:%H:%M}"})
    await worker.channel_once()
    # bitta rasm: avval rasm (matnsiz), keyin matn+tugmalar bitta xabarda
    assert any(isinstance(m, SendPhoto) and m.chat_id == "@nihol_ijara" and not m.caption for m in SENT)
    rent_post = [m for m in SENT if isinstance(m, SendMessage) and m.chat_id == "@nihol_ijara"][-1]
    assert "IJARAGA BERILADI" in rent_post.text and "Depozit" in rent_post.text and "#ijara" in rent_post.text
    assert "Ko'rishga yozilish" in str(rent_post.reply_markup)
    from nihol.services import catalog as cat
    async with session_scope() as s:
        rents, n_rent = await cat.search(s, cat.Filters(deal="rent"))
        sales, n_sale = await cat.search(s, cat.Filters(deal="sale"))
    assert r.id in [x.id for x in rents] and r.id not in [x.id for x in sales]
    print(f"✓ ijara: #{r.id} 450 $/oy, depozit va muddat saqlandi, ijara kanaliga chiqdi, qidiruvda alohida")

    # 12) CRM: keyingi qadam va rad sababi
    from datetime import UTC

    from nihol.cache import once
    from nihol.models import Task
    from nihol.services import kpi as kpi_s
    from nihol.services.tasks import create_task
    async with session_scope() as s:
        lead2 = Lead(phone="+998901110022", name="Rad mijoz", source="site", agent_id=agent_row.id, property_id=pid)
        s.add(lead2)
    await feed(cb_update(AGENT, f"lead:{lead2.id}:contacted"))
    assert any("Keyingi qadam qachon" in t for t in texts(AGENT))
    await feed(cb_update(AGENT, f"nx:{lead2.id}:tom"))
    async with session_scope() as s:
        l2 = await s.get(Lead, lead2.id)
        assert l2.next_action == "Ertaga qo'ng'iroq" and l2.next_action_at > datetime.now(UTC), l2.__dict__
        l2.next_action_at = datetime.now(UTC) - timedelta(minutes=1)  # vaqti keldi
    await worker.crm_once()
    await worker.notify_once()
    assert any("Keyingi qadam vaqti" in t for t in texts(AGENT))
    await feed(cb_update(AGENT, f"lead:{lead2.id}:lost"))
    assert any("nima sababdan" in t for t in texts(AGENT))
    await feed(cb_update(AGENT, f"lr:{lead2.id}:0"))
    async with session_scope() as s:
        l2 = await s.get(Lead, lead2.id)
    assert l2.stage == "lost" and l2.lost_reason == "Narx qimmat" and l2.next_action_at is None, l2.__dict__
    print("✓ CRM: «Bog'landim» -> keyingi qadam tugmalari, vaqtida eslatma, rad sababi saqlandi")

    # 13) Topshiriq: rahbar beradi -> agentga keladi -> eslatma -> muddati o'tadi -> botda bajaradi
    while (await queue_sizes()).get(Q_NOTIFY):
        await worker.notify_once()
    async with session_scope() as s:
        boss = (await s.execute(select(Agent).where(Agent.tg_id == ADMIN))).scalars().first()
        ag = (await s.execute(select(Agent).where(Agent.tg_id == AGENT))).scalars().first()
        t1 = await create_task(s, title="Chilonzordagi uyni suratga olish", assignee=ag, created_by=boss,
                               due_at=datetime.now(UTC) + timedelta(minutes=30), priority="high", lead_id=lead.id)
    await worker.notify_once()
    assert any("Yangi topshiriq" in t and "suratga olish" in t for t in texts(AGENT)), texts(AGENT)[-2:]
    await worker.crm_once()  # 30 daqiqa qoldi, eslatma 60 daqiqa oldin -> eslatadi
    await worker.notify_once()
    assert any("muddati yaqin" in t for t in texts(AGENT))
    async with session_scope() as s:
        (await s.get(Task, t1.id)).due_at = datetime.now(UTC) - timedelta(minutes=5)
    await worker.crm_once()
    while (await queue_sizes()).get(Q_NOTIFY):
        await worker.notify_once()
    assert any("muddati o'tdi" in t for t in texts(AGENT)) and any("muddati o'tdi" in t for t in texts(ADMIN))
    await feed(msg_update(AGENT, "🗂 Topshiriqlarim"))
    await feed(cb_update(CLIENT, f"task:{t1.id}:done"))  # begona odam bajarolmaydi
    async with session_scope() as s:
        assert (await s.get(Task, t1.id)).status == "open"
    await feed(cb_update(AGENT, f"task:{t1.id}:done"))
    await worker.notify_once()
    async with session_scope() as s:
        t1 = await s.get(Task, t1.id)
    assert t1.status == "done" and t1.done_at
    assert any("Topshiriq bajarildi" in t and "kech" in t for t in texts(ADMIN)), texts(ADMIN)[-2:]
    print("✓ topshiriq: xodimga yetdi, eslatma va «muddati o'tdi» keldi, botda bajarildi, rahbarga xabar")

    # 14) KPI ball va kunlik hisobot (hisobot guruhiga)
    await feed(msg_update(AGENT, "📊 Mening KPI"))
    assert any("KPI ball" in t for t in texts(AGENT))
    start, end = month_bounds()
    async with session_scope() as s:
        rows = await kpi_s.agent_kpis(s, start, end)
        fun = await kpi_s.funnel(s, start, end)
        await kpi_s.market(s)
        await kpi_s.stale_listings(s, 0)
        await kpi_s.demand(s, start, end)
    me_row = next(r for r in rows if r["agent"].tg_id == AGENT)
    assert me_row["score"] is not None and me_row["grade"] in "ABCD" and me_row["tasks_due"] >= 1, me_row
    assert fun["steps"][0]["count"] >= fun["steps"][-1]["count"]
    REPORTS = -100999
    now_local = datetime.now(ZoneInfo("Asia/Tashkent"))
    await st.save({"reports_chat_id": str(REPORTS), "daily_report_time": f"{now_local:%H:%M}", "daily_report": "on"})
    await kv_delete_prefix("report:")
    await worker.crm_once()
    await worker.notify_once()
    assert any("Kunlik hisobot" in t for t in texts(REPORTS)), texts(REPORTS)
    assert not await once(f"report:{now_local:%Y-%m-%d}:{now_local:%H:%M}", 10)  # ikkinchi marta yuborilmaydi
    print(f"✓ KPI: {me_row['agent'].full_name} — {me_row['score']} ball ({me_row['grade']}), kunlik hisobot hisobot guruhiga ketdi")

    # 15) Sotildi: kanaldagi post "SOTILDI" ga tahrirlanadi, tugma olib tashlanadi; webhook imzo bilan ketadi
    import hashlib
    import hmac as hmac_m

    import httpx

    from nihol.models import Webhook
    from nihol.services import integrations
    received = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200, json={"ok": True})

    real_client = httpx.AsyncClient
    worker.httpx.AsyncClient = lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw)
    async with session_scope() as s:
        await s.execute(delete(Webhook))
        hook = Webhook(url="https://hamkor.test/hook", secret="sir123", events=["property.status_changed", "lead.created"])
        s.add(hook)
    integrations.forget_hooks_cache()
    await feed(cb_update(AGENT, f"ps:{pid}:sold"))
    await worker.channel_edit_once()
    edits = [m for m in SENT if isinstance(m, EditMessageText) and str(m.chat_id) == "@nihol_test"]
    assert edits and "SOTILDI" in edits[-1].text and "Ko'rishga yozilish" not in str(edits[-1].reply_markup), edits[-1:]
    await worker.webhook_once()
    assert received, "webhook yuborilmadi"
    req = received[-1]
    expected = "sha256=" + hmac_m.new(b"sir123", req.content, hashlib.sha256).hexdigest()
    assert req.headers["X-Nihol-Signature"] == expected and req.headers["X-Nihol-Event"] == "property.status_changed"
    body = orjson.loads(req.content)
    assert body["data"]["id"] == pid and body["data"]["status"] == "sold" and "owner_phone" not in body["data"], (pid, body["event"], body["data"].get("id"), body["data"].get("status"))
    async with session_scope() as s:
        assert (await s.get(Webhook, hook.id)).last_status == 200
    worker.httpx.AsyncClient = real_client
    print("✓ sotildi: kanal posti «SOTILDI» ga tahrirlandi, webhook HMAC imzo bilan ketdi (egasining telefoni yo'q)")
    print(f"\nJami Telegram so'rovlari: {len(SENT)}")
    await engine.dispose()


asyncio.run(main())
