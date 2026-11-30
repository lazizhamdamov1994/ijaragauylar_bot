"""Bot uchun umumiy narsalar: middleware, klaviaturalar, e'lon kartochkasini yuborish."""
from __future__ import annotations

import io
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, Bot
from aiogram.types import (
    BufferedInputFile,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    TelegramObject,
)
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.config import get_env
from nihol.db import SessionLocal
from nihol.models import Agent, Property, PropertyMedia, User
from nihol.services import catalog
from nihol.services.media import media_root

# ---------- Tugma matnlari (bir joyda — handlerlar shu konstantalar bilan filtrlanadi) ----------
B_CATALOG = "🏠 Uylar katalogi"
B_SEARCH = "🔍 Qidiruv"
B_FAVS = "❤️ Saqlanganlar"
B_SELL = "🏷 Uyimni sotmoqchiman"
B_CONTACT = "📞 Aloqa"
B_ADD = "➕ E'lon qo'shish"
B_MINE = "📋 Mening e'lonlarim"
B_KPI = "📊 Mening KPI"
B_TASKS = "🗂 Topshiriqlarim"
B_LEADS = "🔥 Mening lidlarim"
B_CANCEL = "✖️ Bekor qilish"


def main_menu(is_agent: bool) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text=B_CATALOG), KeyboardButton(text=B_SEARCH)],
            [KeyboardButton(text=B_FAVS), KeyboardButton(text=B_SELL)],
            [KeyboardButton(text=B_CONTACT)]]
    if is_agent:
        rows[0:0] = [[KeyboardButton(text=B_ADD), KeyboardButton(text=B_MINE)],
                     [KeyboardButton(text=B_LEADS), KeyboardButton(text=B_TASKS), KeyboardButton(text=B_KPI)]]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=B_CANCEL)]], resize_keyboard=True)


def lead_rows(lead_id: int) -> list[list[tuple[str, str]]]:
    """Lid bilan ishlash tugmalari (bildirishnomada va "Mening lidlarim" da bir xil)."""
    return [[("📞 Bog'landim", f"lead:{lead_id}:contacted"), ("📅 Ko'rsatuv", f"lead:{lead_id}:viewing")],
            [("🤝 Muzokara", f"lead:{lead_id}:negotiation"), ("✅ Bitim", f"lead:{lead_id}:won")],
            [("⏭ Keyingi qadam", f"nxq:{lead_id}"), ("❌ Rad", f"lead:{lead_id}:lost")]]


def ikb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    """[(matn, callback_data yoki http url)] -> inline klaviatura."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, url=d) if d.startswith("http") else InlineKeyboardButton(text=t, callback_data=d)
         for t, d in row] for row in rows
    ])


# ---------- Middleware: DB sessiya, foydalanuvchi va agent ----------

class ContextMiddleware(BaseMiddleware):
    async def __call__(self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
                       event: TelegramObject, data: dict[str, Any]) -> Any:
        tg_user = data.get("event_from_user")
        async with SessionLocal() as s:
            data["session"] = s
            if tg_user:
                data["user"] = await _upsert_user(s, tg_user)
                data["agent"] = await get_agent(s, tg_user.id)
            return await handler(event, data)


async def _upsert_user(s: AsyncSession, tg) -> User:
    user = (await s.execute(select(User).where(User.tg_id == tg.id))).scalars().first()
    if not user:
        user = User(tg_id=tg.id, full_name=tg.full_name, username=tg.username)
        s.add(user)
        await s.commit()
    elif user.is_blocked or user.full_name != tg.full_name:
        user.full_name, user.username, user.is_blocked = tg.full_name, tg.username, False
        await s.commit()
    return user


_NOT_AGENT: dict[int, float] = {}  # oddiy mijozlar uchun bazaga har safar bormaslik (60 s)


async def get_agent(s: AsyncSession, tg_id: int) -> Agent | None:
    if _NOT_AGENT.get(tg_id, 0) > time.monotonic():
        return None
    agent = (await s.execute(
        select(Agent).where(Agent.tg_id == tg_id, Agent.is_active.is_(True)))).scalars().first()
    if not agent:
        if len(_NOT_AGENT) > 50_000:
            _NOT_AGENT.clear()
        _NOT_AGENT[tg_id] = time.monotonic() + 60
    return agent


def forget_agent_cache() -> None:
    _NOT_AGENT.clear()


# ---------- E'lon kartochkasi ----------

def card_kb(p: Property, is_fav: bool, bot_username: str | None) -> InlineKeyboardMarkup:
    rows = []
    if p.status != "sold":
        rows.append([("📅 Ko'rishga yozilish", f"view:{p.id}")])
    rows.append([("💔 Saqlanganlardan olish" if is_fav else "❤️ Saqlash", f"fav:{p.id}"),
                 ("📷 Barcha rasmlar", f"album:{p.id}")])
    rows.append([("🌐 Saytda ochish", f"{get_env().base_url}/uy/{p.id}")])
    return ikb(rows)


def photo_input(m) -> str | BufferedInputFile:
    """Watermarkli nusxa Telegramda bor bo'lsa — file_id (qayta yuklanmaydi, tez).
    Yo'q bo'lsa lg.webp ni JPEG ga o'girib yuboramiz, keyin file_id ni eslab qolamiz (remember_ids)."""
    if m.tg_file_id:
        return m.tg_file_id
    buf = io.BytesIO()
    with Image.open(media_root() / f"{m.path}_lg.webp") as im:
        im.convert("RGB").save(buf, "JPEG", quality=88)
    return BufferedInputFile(buf.getvalue(), filename=f"{m.id}.jpg")


async def remember_ids(media: list, messages: list[Message]) -> None:
    """Yuborilgan rasmlarning file_id sini bazaga yozadi — keyingi safar fayl qayta yuklanmaydi."""
    changed = {}
    for m, msg in zip(media, messages, strict=False):
        if not m.tg_file_id and msg.photo:
            changed[m.id] = msg.photo[-1].file_id
    if changed:
        async with SessionLocal() as s:
            for mid, fid in changed.items():
                await s.execute(update(PropertyMedia).where(PropertyMedia.id == mid).values(tg_file_id=fid))
            await s.commit()


async def send_card(bot: Bot, chat_id: int, p: Property, is_fav: bool = False) -> Message:
    from nihol.services.settings import load_all
    text = catalog.caption(p, get_env().base_url, with_link=False, st=await load_all())
    kb = card_kb(p, is_fav, None)
    cover = p.cover
    if cover:
        msg = await bot.send_photo(chat_id, photo_input(cover), caption=text, reply_markup=kb)
        await remember_ids([cover], [msg])
        return msg
    return await bot.send_message(chat_id, text, reply_markup=kb)


async def send_album(bot: Bot, chat_id: int, p: Property) -> None:
    photos = [m for m in p.media if m.kind == "photo" and m.status == "ready"][:10]
    if len(photos) < 2:
        return
    msgs = await bot.send_media_group(chat_id, [InputMediaPhoto(media=photo_input(m)) for m in photos])
    await remember_ids(photos, msgs)
    for v in (m for m in p.media if m.kind == "video" and m.status == "ready"):
        await bot.send_video(chat_id, v.tg_file_id or FSInputFile(media_root() / f"{v.path}.mp4"))
