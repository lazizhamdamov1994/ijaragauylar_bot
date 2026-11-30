"""Fon jarayoni (worker). Ishga tushirish: python -m nihol.worker.main

Bir vaqtda parallel ishlaydigan vazifalar:
  media_loop     — agent yuklagan rasm/videoni yuklab olib siqadi, watermark qo'yadi
  notify_loop    — Telegram bildirishnomalari (lid, moderatsiya, ogohlantirish)
  channel_loop   — kanalga jadval bo'yicha post: yangi e'lonlar, keyin sotilmaganlarni qayta chiqarish
  house_loop     — eslatmalar, lid javob muddati (SLA), obunalar, media lifecycle, disk nazorati,
                   eskirgan kesh kalitlarini tozalash
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import orjson
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import FSInputFile, InputMediaPhoto, InputMediaVideo
from sqlalchemy import and_, select, update

from nihol.bot.common import ikb, lead_rows, photo_input, remember_ids
from nihol.cache import (
    Q_CHANNEL,
    Q_MEDIA,
    Q_NOTIFY,
    Q_WEBHOOK,
    bump_catalog,
    dequeue,
    heartbeat,
    kv_cleanup,
    kv_get,
    kv_set,
    notify,
    once,
    retry_later,
)
from nihol.config import get_env
from nihol.db import session_scope
from nihol.models import (
    Agent,
    ChannelPost,
    Lead,
    Property,
    PropertyMedia,
    SavedSearch,
    Task,
    User,
    Viewing,
    Webhook,
)
from nihol.services import catalog, integrations, kpi, system
from nihol.services.media import delete_files, disk_usage_percent, media_root, process_image, process_video, sha256
from nihol.services.settings import DEF_BY_KEY, cfg, load_all
from nihol.services.tasks import task_kb, task_text

log = logging.getLogger("nihol.worker")
TZ = ZoneInfo(get_env().timezone)
WEEKDAYS = ["Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba"]

_bot: Bot | None = None
_bot_token: str | None = None


async def get_bot() -> Bot | None:
    """Token admin paneldan o'zgarsa yangi Bot obyekti yaratiladi."""
    global _bot, _bot_token
    token = await cfg("bot_token")
    if not token:
        return None
    if token != _bot_token:
        if _bot:
            await _bot.session.close()
        _bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
        _bot_token = token
    return _bot


async def forever(name: str, fn, pause: float) -> None:
    """Vazifani cheksiz takrorlaydi; xato bo'lsa logga yozib davom etadi (worker yiqilmaydi)."""
    while True:
        try:
            await fn()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("%s xato", name)
            await asyncio.sleep(5)
        await asyncio.sleep(pause)


# ---------- Media ----------

async def media_once() -> None:
    item = await dequeue(Q_MEDIA, timeout=10)
    if not item:
        return
    media_id = item["media_id"]
    bot = await get_bot()
    async with session_scope() as s:
        m = await s.get(PropertyMedia, media_id)
        if not m or m.status != "pending" or not bot:
            return
        rel = f"p/{m.property_id}/{m.id}"
        try:
            file = await bot.get_file(m.src_file_id)
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / "src"
                await bot.download_file(file.file_path, destination=src)
                data = src.read_bytes()
                digest = sha256(data)
                if m.kind == "photo":
                    info = await asyncio.to_thread(process_image, data, rel, await cfg("watermark_text"))
                    m.width, m.height = info["width"], info["height"]
                else:
                    info = await process_video(src, rel, await cfg("max_video_sec"))
            m.path, m.sha256, m.size_bytes, m.status = rel, digest, info["size_bytes"], "ready"
            log.info("media %s tayyor: %.0f KB", m.id, m.size_bytes / 1024)
        except TelegramBadRequest as e:  # masalan: "file is too big" (>20 MB)
            m.status, m.error = "failed", str(e)[:250]
        except Exception as e:
            m.status, m.error = "failed", str(e)[:250]
            log.exception("media %s xato", m.id)
    await bump_catalog()


# ---------- Bildirishnomalar ----------

def _buttons(kind: str | None, lead_id: int | None):
    if kind == "lead" and lead_id:
        return ikb(lead_rows(lead_id))
    if kind and kind.startswith("mod:"):
        pid = kind.split(":")[1]
        return ikb([[("✅ Tasdiqlash", f"mod:{pid}:ok"), ("↩️ Qaytarish", f"mod:{pid}:no")],
                    [("👁 Saytda ko'rish", f"{get_env().base_url}/uy/{pid}")]])
    return None


async def resolve_targets(msg: dict) -> list[int | str]:
    """Xabar kimga ketadi: aniq chat_id, yoki `to` bo'yicha guruh (moderation/leads/reports/admin).

    Guruh sozlanmagan bo'lsa admin guruhiga; u ham bo'lmasa — rahbar va adminlarga shaxsan (Telegram ID bo'yicha).
    """
    if msg.get("chat_id"):
        return [msg["chat_id"]]
    to = msg.get("to") or "admin"
    chat = await cfg(f"{to}_chat_id") if f"{to}_chat_id" in DEF_BY_KEY else None
    chat = chat or await cfg("admin_chat_id")
    if chat:
        return [chat]
    async with session_scope() as s:
        rows = (await s.execute(select(Agent.tg_id).where(
            Agent.is_active.is_(True), Agent.tg_id.is_not(None), Agent.role.in_(("director", "admin"))))).all()
    return [r[0] for r in rows]


async def notify_once() -> None:
    msg = await dequeue(Q_NOTIFY, timeout=10)
    if not msg:
        return
    bot = await get_bot()
    if not bot:
        return
    kb = ikb(msg["kb"]) if msg.get("kb") else _buttons(msg.get("buttons"), msg.get("lead_id"))
    for chat_id in await resolve_targets(msg):
        try:
            await bot.send_message(chat_id, msg["text"], reply_markup=kb)
        except TelegramRetryAfter as e:  # Telegram limiti: kutib, shu chatga qayta yuboramiz
            await asyncio.sleep(e.retry_after)
            await retry_later(Q_NOTIFY, {**msg, "chat_id": chat_id}, 0)
        except TelegramForbiddenError:
            async with session_scope() as s:
                await s.execute(update(User).where(User.tg_id == int(chat_id)).values(is_blocked=True))
        except (TelegramBadRequest, ValueError) as e:
            log.warning("notify %s: %s", chat_id, e)
        await asyncio.sleep(0.05)  # ~20 xabar/soniya — Telegram limitidan past


# ---------- Kanal jadvali ----------

async def channel_once() -> None:
    st = await load_all()
    if not st["channel_autopost"] or not (st["channel_id"] or st["channel_rent_id"]):
        return
    now = datetime.now(TZ)
    if WEEKDAYS[now.weekday()] in st["quiet_days"]:
        return
    for t in st["post_times"]:
        slot_at = datetime.combine(now.date(), datetime.strptime(t, "%H:%M").time(), TZ)
        # slot vaqti keldi va 20 daqiqadan oshmagan (worker o'chib-yonsa ham o'tkazib yubormaydi)
        if not (slot_at <= now < slot_at + timedelta(minutes=20)):
            continue
        slot = f"{now:%Y-%m-%d} {t}"
        if not await once(f"slot:{slot}", 86400 * 2):
            continue  # bu slot allaqachon bajarilgan
        await post_slot(slot, st)


async def post_slot(slot: str, st: dict) -> None:
    bot = await get_bot()
    if not bot:
        return
    limit = st["posts_per_slot"]
    repost_before = datetime.now(UTC) - timedelta(days=st["repost_after_days"])
    has_photo = Property.media.any(and_(PropertyMedia.kind == "photo", PropertyMedia.status == "ready"))
    async with session_scope() as s:
        fresh = (await s.execute(
            select(Property).where(Property.status == "published", Property.post_count == 0, has_photo)
            .order_by(Property.published_at.asc()).limit(limit))).unique().scalars().all()
        reposts = []
        if len(fresh) < limit:  # bo'sh joy qolsa — eng uzoq vaqt chiqmagan sotilmagan e'lonlar
            reposts = (await s.execute(
                select(Property).where(
                    Property.status == "published", Property.post_count > 0,
                    Property.post_count <= st["repost_max_times"], Property.last_posted_at < repost_before, has_photo)
                .order_by(Property.last_posted_at.asc()).limit(limit - len(fresh)))).unique().scalars().all()
        for p, kind in [(p, "new") for p in fresh] + [(p, "repost") for p in reposts]:
            if not channel_for(st, p):  # bu bitim turi uchun kanal ulanmagan
                continue
            try:
                msg, mode, media_ids = await send_to_channel(bot, st, p, kind)
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
                msg, mode, media_ids = await send_to_channel(bot, st, p, kind)
            except TelegramBadRequest as e:
                log.error("kanalga post #%s: %s", p.id, e)
                await notify(f"⚠️ Kanalga post chiqmadi (#{p.id}): {escape(str(e))[:200]}\n"
                             "Bot kanalda admin ekanini tekshiring.")
                return
            s.add(ChannelPost(property_id=p.id, chat_id=str(channel_for(st, p)), message_id=msg.message_id,
                              kind=kind, slot=slot, mode=mode, media_ids=media_ids))
            p.post_count += 1
            p.last_posted_at = datetime.now(UTC)
            await s.commit()
            await asyncio.sleep(3)
    log.info("slot %s: %d yangi, %d qayta", slot, len(fresh), len(reposts))


def channel_for(st: dict, p: Property) -> str | None:
    """Ijara e'loni ijara kanaliga (sozlanmagan bo'lsa sotuv kanaliga), sotuv — sotuv kanaliga."""
    if p.deal == "rent":
        return st["channel_rent_id"] or st["channel_id"]
    return st["channel_id"]


def channel_rows(st: dict, p: Property) -> list:
    base = get_env().base_url
    rows = []
    if st["bot_username"] and p.status != "sold":
        rows.append([("📅 Ko'rishga yozilish", f"https://t.me/{st['bot_username']}?start=obj_{p.id}")])
    second = [("🌐 Batafsil", f"{base}/uy/{p.id}")]
    if p.lat and p.lng:
        second.append(("📍 Xaritada", f"https://maps.google.com/?q={p.lat},{p.lng}"))
    rows.append(second)
    return rows


async def send_to_channel(bot: Bot, st: dict, p: Property, kind: str) -> tuple:
    """Kanal posti ikki qismdan: avval media (bitta rasm yoki albom: 10 tagacha rasm/video),
    keyin professional matn va tugmalar BITTA xabarda. Qaytaradi: (matn xabari, "text", media xabar ID'lari)."""
    text = catalog.post_text(p, st)
    if kind == "repost":
        text = ("🔁 <b>Hali ham ijaraga beriladi</b>\n\n" if p.deal == "rent" else "🔁 <b>Hali sotuvda</b>\n\n") + text
    chat = channel_for(st, p)
    photos = [m for m in p.media if m.kind == "photo" and m.status == "ready"]
    videos = [m for m in p.media if m.kind == "video" and m.status == "ready"]
    items = (photos[:9] + videos[:1]) if videos else photos[:10]
    media_ids: list[int] = []
    if len(items) == 1:
        sent = await bot.send_photo(chat, photo_input(items[0]))
        await remember_ids(items, [sent])
        media_ids = [sent.message_id]
    elif items:
        group = [InputMediaVideo(media=m.tg_file_id or FSInputFile(media_root() / f"{m.path}.mp4")) if m.kind == "video"
                 else InputMediaPhoto(media=photo_input(m)) for m in items]
        msgs = await bot.send_media_group(chat, group)
        await remember_ids(items, msgs)
        for m, sent in zip(items, msgs, strict=False):  # video file_id ham eslab qolinadi
            if m.kind == "video" and sent.video and not m.tg_file_id:
                m.tg_file_id = sent.video.file_id
        media_ids = [x.message_id for x in msgs]
    msg = await bot.send_message(chat, text, reply_markup=ikb(channel_rows(st, p)))
    return msg, "text", media_ids


async def channel_edit_once() -> None:
    """Kanal postlari bilan ishlar (navbat orqali):
      sold   — e'lon sotilganda/ijaraga berilganda matnga belgi, bron tugmasi olib tashlanadi;
      post   — admin «Kanalga hozir joylash» bosganda darhol joylash;
      delete — e'lon o'chirilganda kanaldagi matn va rasmlarni ham o'chirish.
    """
    job = await dequeue(Q_CHANNEL, timeout=10)
    if not job:
        return
    bot = await get_bot()
    if not bot:
        return
    st = await load_all()
    action = job.get("action", "sold")
    if action == "delete":
        for chat_id, message_id in job.get("messages", []):
            try:
                await bot.delete_message(chat_id, message_id)
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
            except TelegramBadRequest as e:  # 48 soatdan eski post bot tomonidan o'chirilmaydi — Telegram cheklovi
                log.info("kanal xabari %s o'chmadi: %s", message_id, e)
            await asyncio.sleep(0.3)
        return
    if action == "post":
        async with session_scope() as s:
            p = await s.get(Property, job["property_id"])
            if not p or p.status != "published" or not channel_for(st, p):
                return
            try:
                msg, mode, media_ids = await send_to_channel(bot, st, p, "new" if not p.post_count else "repost")
            except TelegramBadRequest as e:
                await notify(f"⚠️ Kanalga post chiqmadi (#{p.id}): {escape(str(e))[:200]}\nBot kanalda admin ekanini tekshiring.")
                return
            s.add(ChannelPost(property_id=p.id, chat_id=str(channel_for(st, p)), message_id=msg.message_id,
                              kind="new" if not p.post_count else "repost", slot=f"manual {datetime.now(UTC):%m%d%H%M%S}",
                              mode=mode, media_ids=media_ids))
            p.post_count += 1
            p.last_posted_at = datetime.now(UTC)
        return
    async with session_scope() as s:
        p = await s.get(Property, job["property_id"])
        posts = (await s.execute(select(ChannelPost).where(ChannelPost.property_id == job["property_id"]))).scalars().all()
        if not p:
            return
        for post in posts:
            try:
                if post.mode == "text":
                    await bot.edit_message_text(catalog.post_text(p, st), chat_id=post.chat_id, message_id=post.message_id,
                                                reply_markup=ikb(channel_rows(st, p)))
                else:  # eski (caption) ko'rinishdagi postlar
                    await bot.edit_message_caption(chat_id=post.chat_id, message_id=post.message_id,
                                                   caption=catalog.caption(p, get_env().base_url, with_link=False, st=st),
                                                   reply_markup=ikb(channel_rows(st, p)))
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
            except TelegramBadRequest as e:  # juda eski post yoki o'chirilgan — e'tibor bermaymiz
                log.info("kanal posti #%s tahrirlanmadi: %s", post.message_id, e)
            await asyncio.sleep(1)


# ---------- Webhooklar ----------

WEBHOOK_MAX_ATTEMPTS = 6


async def webhook_once() -> None:
    job = await dequeue(Q_WEBHOOK, timeout=10)
    if not job:
        return
    attempts = int(job.get("_attempts", 0))
    async with session_scope() as s:
        hook = await s.get(Webhook, job["webhook_id"])
        if not hook or not hook.is_active:
            return
        # Webhook o'chirilib, uning ID'si yangisiga berilgan bo'lishi mumkin — eski hodisa yangi manzilga ketmasin
        if hook.created_at and datetime.fromisoformat(job["ts"]) < hook.created_at - timedelta(seconds=1):
            return
        body = orjson.dumps({"event": job["event"], "ts": job["ts"], "data": job["data"]})
        headers = {"Content-Type": "application/json", "X-Nihol-Event": job["event"],
                   "X-Nihol-Signature": integrations.sign(hook.secret, body), "User-Agent": "NiholEstate-Webhook/1"}
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.post(hook.url, content=body, headers=headers)
            hook.last_status, hook.last_error = r.status_code, None if r.status_code < 300 else r.text[:250]
            ok = r.status_code < 300
        except httpx.HTTPError as e:
            hook.last_status, hook.last_error, ok = None, str(e)[:250] or type(e).__name__, False
        hook.last_sent_at = datetime.now(UTC)
        hook.fail_count = 0 if ok else hook.fail_count + 1
    if not ok and attempts + 1 < WEBHOOK_MAX_ATTEMPTS:
        await retry_later(Q_WEBHOOK, job, delay=30 * 2 ** attempts)  # 30 s, 1, 2, 4, 8 daqiqa ...


# ---------- CRM: topshiriqlar, keyingi qadam, kunlik hisobot ----------

async def crm_once() -> None:
    now = datetime.now(UTC)
    st = await load_all()
    async with session_scope() as s:
        # 1) Topshiriq muddatidan oldin eslatma
        soon = (await s.execute(select(Task).where(
            Task.status.in_(("open", "in_progress")), Task.reminded.is_(False), Task.due_at > now,
            Task.due_at <= now + timedelta(minutes=st["task_reminder_minutes"])))).unique().scalars().all()
        for t in soon:
            if t.assignee and t.assignee.tg_id:
                await notify(task_text(t, "⏰ Eslatma: topshiriq muddati yaqin"), chat_id=t.assignee.tg_id, kb=task_kb(t))
            t.reminded = True

        # 2) Muddati o'tgan topshiriq — ijrochi va topshiriq beruvchiga bir marta
        late = (await s.execute(select(Task).where(
            Task.status.in_(("open", "in_progress")), Task.overdue_notified.is_(False), Task.due_at < now))).unique().scalars().all()
        for t in late:
            if t.assignee and t.assignee.tg_id:
                await notify(task_text(t, "⚠️ Topshiriq muddati o'tdi"), chat_id=t.assignee.tg_id, kb=task_kb(t))
            if t.created_by and t.created_by.tg_id and t.created_by_id != t.assignee_id:
                who = escape(t.assignee.full_name) if t.assignee else "—"
                await notify(f"⚠️ Topshiriq #{t.id} muddati o'tdi: <b>{escape(t.title)}</b>\n👔 {who}",
                             chat_id=t.created_by.tg_id)
            t.overdue_notified = True

        # 3) Lidda keyingi qadam vaqti keldi — agentga lid tugmalari bilan
        due = (await s.execute(select(Lead).where(
            Lead.next_action_at <= now + timedelta(minutes=5), Lead.next_action_reminded.is_(False),
            Lead.stage.not_in(("won", "lost"))))).unique().scalars().all()
        for lead in due:
            text = (f"⏭ <b>Keyingi qadam vaqti</b>: {escape(lead.next_action or '')}\n"
                    f"Lid #{lead.id} · {escape(lead.name or '')} · 📞 {lead.phone}")
            if lead.agent and lead.agent.tg_id:
                await notify(text, chat_id=lead.agent.tg_id, lead_id=lead.id, buttons="lead")
            else:
                await notify(text, lead_id=lead.id, to="leads")
            lead.next_action_reminded = True

    # 4) Kunlik hisobot (hisobot guruhiga, sozlangan vaqtda, kuniga bir marta)
    local_now = datetime.now(TZ)
    if st["daily_report"]:
        for t in st["daily_report_time"]:
            at = datetime.combine(local_now.date(), datetime.strptime(t, "%H:%M").time(), TZ)
            if at <= local_now < at + timedelta(minutes=30) and await once(f"report:{local_now:%Y-%m-%d}:{t}", 86400 * 2):
                async with session_scope() as s:
                    await notify(await kpi.daily_report_text(s, TZ), to="reports")


# ---------- Uy ishlari ----------

async def house_once() -> None:
    await heartbeat("worker")
    await kv_cleanup()
    now = datetime.now(UTC)
    st = await load_all()
    async with session_scope() as s:
        # 1) Lidga javob berilmagan (SLA) — adminga bir marta ogohlantirish
        late = (await s.execute(select(Lead).where(
            Lead.stage == "new", Lead.created_at < now - timedelta(minutes=st["lead_sla_minutes"]),
            Lead.created_at > now - timedelta(days=2)))).unique().scalars().all()
        for lead in late:
            if await once(f"sla:{lead.id}", 86400 * 3):
                who = escape(lead.agent.full_name) if lead.agent else "biriktirilmagan"
                await notify(f"⏰ Lid #{lead.id} ga {st['lead_sla_minutes']} daqiqadan beri javob berilmadi.\n"
                             f"📞 {lead.phone} · Agent: {who}", lead_id=lead.id, to="leads")

        # 2) Ko'rsatuv eslatmalari (agent va mijozga)
        soon = (await s.execute(select(Viewing).where(
            Viewing.status == "planned", Viewing.reminded.is_(False),
            Viewing.scheduled_at <= now + timedelta(hours=st["viewing_reminder_hours"]),
            Viewing.scheduled_at > now))).scalars().all()
        for v in soon:
            lead = await s.get(Lead, v.lead_id)
            at = v.scheduled_at.astimezone(TZ)
            if lead and lead.agent and lead.agent.tg_id:
                await notify(f"🔔 Ko'rsatuv {at:%H:%M} da: e'lon #{v.property_id}, mijoz {lead.phone}",
                             chat_id=lead.agent.tg_id)
            if lead and lead.user_id:
                user = await s.get(User, lead.user_id)
                if user and not user.is_blocked:
                    await notify(f"🔔 Eslatma: bugun {at:%H:%M} da uy ko'rsatuvi (e'lon #{v.property_id}).",
                                 chat_id=user.tg_id)
            v.reminded = True

        # 3) Obunalar: yangi chiqqan e'lonlarni saqlangan qidiruvlarga moslash
        since_raw = await kv_get("match:since")
        since = datetime.fromisoformat(since_raw) if since_raw else now - timedelta(minutes=10)
        new_props = (await s.execute(select(Property).where(
            Property.status == "published", Property.published_at > since))).unique().scalars().all()
        await kv_set("match:since", now.isoformat())
        if new_props:
            subs = (await s.execute(select(SavedSearch, User).join(User, User.id == SavedSearch.user_id)
                                    .where(SavedSearch.is_active.is_(True), User.is_blocked.is_(False)))).all()
            for ss, user in subs:
                f = catalog.Filters.from_query(ss.params)
                for p in new_props:
                    if catalog.matches(f, p) and await once(f"matched:{user.id}:{p.id}", 86400 * 30):
                        await notify(f"🔔 Siz qidirgan uy chiqdi!\n\n{catalog.caption(p, get_env().base_url, st=st)}",
                                     chat_id=user.tg_id)

        # 4) Media lifecycle: sotilgan e'lonlarda muqovadan boshqa medialarni o'chirish
        keep_before = now - timedelta(days=st["sold_media_keep_days"])
        old = (await s.execute(select(PropertyMedia).join(Property).where(
            Property.status.in_(("sold", "archived")), Property.sold_at < keep_before,
            PropertyMedia.status == "ready", PropertyMedia.position > 0))).scalars().all()
        freed = 0
        for m in old:
            freed += delete_files(m.path)
            m.status = "purged"
        if freed:
            log.info("lifecycle: %.1f MB bo'shatildi", freed / 1e6)
            await bump_catalog()

    # 5) Disk, xotira, servislar, zaxira
    usage = disk_usage_percent()
    if usage >= st["disk_alert_percent"] and await once("diskalert", 6 * 3600):
        await notify(f"💾 Disk {usage}% to'ldi! Sotilgan e'lonlar medialarini saqlash muddatini qisqartiring "
                     "yoki diskni kengaytiring.")
    mem = system.memory()
    if mem and mem["percent"] >= st["ram_alert_percent"] and await once("ramalert", 6 * 3600):
        await notify(f"🧠 Xotira (RAM) {mem['percent']}% band ({system.human(mem['used'])} / {system.human(mem['total'])}, "
                     f"{mem['scope']}). Admin panel → Tizim holati bo'limini tekshiring.")
    beats = await system.heartbeats()
    for svc in ("bot", "web"):
        silent = beats.get(svc)
        if (silent is None or silent > st["service_down_minutes"] * 60) and await kv_get(f"seen:{svc}") \
                and await once(f"downalert:{svc}", 6 * 3600):
            await notify(f"🛑 «{svc}» servisi {st['service_down_minutes']} daqiqadan beri javob bermayapti. "
                         "Server loglarini tekshiring (docker compose logs " + svc + ").")
        if silent is not None:
            await kv_set(f"seen:{svc}", "1", ttl=86400 * 30)  # servis bir marta ishlagan — keyin jimlik ogohlantiriladi

    local_now = datetime.now(TZ)
    if st["backup_daily"] and get_env().is_sqlite:
        for t in st["backup_time"]:
            at = datetime.combine(local_now.date(), datetime.strptime(t, "%H:%M").time(), TZ)
            if at <= local_now < at + timedelta(hours=2) and await once(f"backup:{local_now:%Y-%m-%d}:{t}", 86400 * 2):
                try:
                    target = await asyncio.to_thread(system.make_backup)
                    log.info("zaxira: %s", target.name)
                except Exception as e:
                    log.exception("zaxira xatosi")
                    await notify(f"⚠️ Avtomatik zaxira nusxa olinmadi: {escape(str(e))[:200]}")


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("aiogram").setLevel(logging.WARNING)
    log.info("Worker ishga tushdi")
    await asyncio.gather(
        forever("media", media_once, 0),
        forever("notify", notify_once, 0),
        forever("channel", channel_once, 30),
        forever("house", house_once, 60),
        forever("crm", crm_once, 60),
        forever("webhook", webhook_once, 0),
        forever("channel_edit", channel_edit_once, 0),
    )


if __name__ == "__main__":
    asyncio.run(main())
