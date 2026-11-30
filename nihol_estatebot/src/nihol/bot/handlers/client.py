"""Mijoz uchun: katalog, kartochka, saqlash, qidiruv + obuna, ko'rishga yozilish, uy sotish arizasi."""
from __future__ import annotations

from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

from aiogram import Bot, F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.bot.common import (
    B_CANCEL,
    B_CATALOG,
    B_CONTACT,
    B_FAVS,
    B_SEARCH,
    B_SELL,
    cancel_kb,
    ikb,
    main_menu,
    send_album,
    send_card,
)
from nihol.config import get_env
from nihol.models import Agent, Favorite, Property, SavedSearch, User, Viewing
from nihol.services import catalog
from nihol.services.leads import create_lead, normalize_phone
from nihol.services.settings import cfg

router = Router(name="client")
PAGE = 6


class ViewFlow(StatesGroup):
    phone = State()


class SellFlow(StatesGroup):
    about = State()
    phone = State()


def phone_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📱 Raqamni yuborish", request_contact=True)],
                                         [KeyboardButton(text=B_CANCEL)]], resize_keyboard=True)


async def is_fav(s: AsyncSession, user: User, prop_id: int) -> bool:
    return await s.get(Favorite, (user.id, prop_id)) is not None


# ---------- Start / menyu ----------

@router.message(CommandStart())
async def start(msg: Message, command: CommandObject, state: FSMContext,
                session: AsyncSession, user: User, agent: Agent | None, bot: Bot):
    await state.clear()
    arg = command.args or ""
    name = escape(await cfg("site_name"))
    await msg.answer(
        f"Assalomu alaykum! <b>{name}</b> botiga xush kelibsiz.\n\n"
        "Bu yerda sotuvdagi uylarni ko'rishingiz, saralashingiz va ko'rishga yozilishingiz mumkin.",
        reply_markup=main_menu(agent is not None),
    )
    if arg.startswith("obj_") and arg[4:].isdigit():  # kanal yoki saytdan kelgan havola
        p = await catalog.get_public(session, int(arg[4:]))
        if p:
            await send_card(bot, msg.chat.id, p, await is_fav(session, user, p.id))


@router.message(F.text == B_CANCEL)
async def cancel(msg: Message, state: FSMContext, agent: Agent | None):
    await state.clear()
    await msg.answer("Bekor qilindi.", reply_markup=main_menu(agent is not None))


@router.message(F.text == B_CONTACT)
async def contact(msg: Message):
    v = {k: escape(str(await cfg(k))) for k in ("site_name", "contact_phone", "contact_address")}
    await msg.answer(f"<b>{v['site_name']}</b>\n📞 {v['contact_phone']}\n📍 {v['contact_address']}\n"
                     f"🌐 {get_env().base_url}")


# ---------- Katalog ----------

def _list_kb(items: list[Property], page: int, total: int, prefix: str) -> list:
    rows = [[(f"{catalog.price_text(p)} · {catalog.headline(p)}"[:60], f"card:{p.id}")] for p in items]
    nav = []
    if page > 1:
        nav.append(("⬅️", f"{prefix}:{page - 1}"))
    if page * PAGE < total:
        nav.append(("➡️", f"{prefix}:{page + 1}"))
    if nav:
        rows.append(nav)
    return rows


async def _show_list(target: Message, s: AsyncSession, f: catalog.Filters, page: int, prefix: str,
                     edit: bool, extra: list | None = None):
    items, total = await catalog.search(s, f, page=page, per_page=PAGE)
    if not total:
        text = "Mos e'lon topilmadi. Qidiruvni saqlasangiz, mos uy chiqishi bilan xabar beraman."
    else:
        text = f"Topildi: <b>{total}</b> ta e'lon. Sahifa {page}/{(total - 1) // PAGE + 1}"
    rows = _list_kb(items, page, total, prefix) + (extra or [])
    kb = ikb(rows) if rows else None
    if edit:
        await target.edit_text(text, reply_markup=kb)
    else:
        await target.answer(text, reply_markup=kb)


@router.message(F.text == B_CATALOG)
async def catalog_open(msg: Message):
    await msg.answer("Qaysi e'lonlarni ko'rasiz?", reply_markup=ikb(
        [[("🏷 Sotuvdagi uylar", "cat:sale:1"), ("🔑 Ijaradagi uylar", "cat:rent:1")]]))


@router.callback_query(F.data.startswith("cat:"))
async def catalog_page(cb: CallbackQuery, session: AsyncSession):
    parts = cb.data.split(":")
    deal, page = (parts[1], int(parts[2])) if len(parts) == 3 else ("sale", int(parts[1]))
    await _show_list(cb.message, session, catalog.Filters(deal=deal), page, f"cat:{deal}", edit=True)
    await cb.answer()


@router.callback_query(F.data.startswith("card:"))
async def card(cb: CallbackQuery, session: AsyncSession, user: User, bot: Bot):
    p = await catalog.get_public(session, int(cb.data.split(":")[1]))
    if not p:
        return await cb.answer("E'lon topilmadi yoki o'chirilgan", show_alert=True)
    await send_card(bot, cb.from_user.id, p, await is_fav(session, user, p.id))
    await cb.answer()


@router.callback_query(F.data.startswith("album:"))
async def album(cb: CallbackQuery, session: AsyncSession, bot: Bot):
    p = await catalog.get_public(session, int(cb.data.split(":")[1]))
    await cb.answer()
    if p:
        await send_album(bot, cb.from_user.id, p)


@router.callback_query(F.data.startswith("fav:"))
async def fav_toggle(cb: CallbackQuery, session: AsyncSession, user: User):
    pid = int(cb.data.split(":")[1])
    existing = await session.get(Favorite, (user.id, pid))
    if existing:
        await session.delete(existing)
        note = "Saqlanganlardan olib tashlandi"
    else:
        session.add(Favorite(user_id=user.id, property_id=pid))
        note = "Saqlandi ❤️"
    await session.commit()
    p = await session.get(Property, pid)
    if p:
        from nihol.bot.common import card_kb
        await cb.message.edit_reply_markup(reply_markup=card_kb(p, not existing, None))
    await cb.answer(note)


@router.message(F.text == B_FAVS)
async def favs(msg: Message, session: AsyncSession, user: User):
    rows = (await session.execute(
        select(Property).join(Favorite, Favorite.property_id == Property.id)
        .where(Favorite.user_id == user.id).order_by(Favorite.created_at.desc()).limit(30)
    )).unique().scalars().all()
    if not rows:
        return await msg.answer("Saqlangan e'lonlar yo'q. Kartochkadagi ❤️ tugmasini bosing.")
    await msg.answer("❤️ Saqlanganlar:", reply_markup=ikb(
        [[(f"{'✅ ' if p.status == 'sold' else ''}{catalog.price_text(p)} · {catalog.headline(p)}"[:60],
           f"card:{p.id}")] for p in rows]))


# ---------- Qidiruv (bosqichma-bosqich tugmalar, matn yozish shart emas) ----------

PRICE_STEPS = [40_000, 60_000, 80_000, 100_000, 150_000, 250_000]
RENT_STEPS = [300, 500, 700, 1000, 1500, 2500]


@router.message(F.text == B_SEARCH)
async def search_start(msg: Message, state: FSMContext):
    await state.update_data(sf={})
    await msg.answer("Sotib olmoqchimisiz yoki ijaraga?", reply_markup=ikb(
        [[("🏷 Sotib olish", "sf:deal:sale"), ("🔑 Ijaraga olish", "sf:deal:rent")]]))


@router.callback_query(F.data.startswith("sf:"))
async def search_step(cb: CallbackQuery, state: FSMContext, session: AsyncSession):
    _, field, value = cb.data.split(":", 2)
    sf = (await state.get_data()).get("sf", {})
    sf[field] = value
    await state.update_data(sf=sf)
    if field == "deal":
        rows = [[(v, f"sf:type:{k}")] for k, v in catalog.TYPE_LABELS.items()] + [[("Farqi yo'q", "sf:type:")]]
        return await cb.message.edit_text("Qanday uy qidiryapsiz?", reply_markup=ikb(rows))
    if field == "type":
        districts = await cfg("districts")
        rows = [[(d, f"sf:district:{d}") for d in districts[i:i + 2]] for i in range(0, len(districts), 2)]
        rows.append([("Butun shahar", "sf:district:")])
        return await cb.message.edit_text("Qaysi tuman?", reply_markup=ikb(rows))
    if field == "district" and sf.get("type") in ("apartment", "house", ""):
        rows = [[(f"{r}", f"sf:rooms:{r}") for r in (1, 2, 3)] + [("4+", "sf:rooms:4")], [("Farqi yo'q", "sf:rooms:")]]
        return await cb.message.edit_text("Necha xonali?", reply_markup=ikb(rows))
    if field in ("district", "rooms"):
        if sf.get("deal") == "rent":
            rows = [[(f"{p} $/oy gacha", f"sf:price_max:{p}") for p in RENT_STEPS[i:i + 3]] for i in (0, 3)]
        else:
            rows = [[(f"{p // 1000}k $ gacha", f"sf:price_max:{p}") for p in PRICE_STEPS[i:i + 3]] for i in (0, 3)]
        rows.append([("Farqi yo'q", "sf:price_max:")])
        return await cb.message.edit_text("Byudjet qancha?", reply_markup=ikb(rows))
    f = catalog.Filters.from_query(sf)
    await state.update_data(last_search=sf)
    await _show_list(cb.message, session, f, 1, "sr", edit=True,
                     extra=[[("🔔 Yangi mos uylar haqida xabar berish", "sub:save")]])
    await cb.answer()


@router.callback_query(F.data.startswith("sr:"))
async def search_page(cb: CallbackQuery, state: FSMContext, session: AsyncSession):
    sf = (await state.get_data()).get("last_search", {})
    await _show_list(cb.message, session, catalog.Filters.from_query(sf), int(cb.data.split(":")[1]), "sr",
                     edit=True, extra=[[("🔔 Yangi mos uylar haqida xabar berish", "sub:save")]])
    await cb.answer()


@router.callback_query(F.data == "sub:save")
async def subscribe(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User):
    sf = (await state.get_data()).get("last_search")
    if not sf:
        return await cb.answer("Avval qidiruv qiling", show_alert=True)
    active = (await session.execute(select(SavedSearch).where(SavedSearch.user_id == user.id))).scalars().all()
    if len(active) >= 5:  # eng eskisini o'chiramiz
        await session.execute(delete(SavedSearch).where(SavedSearch.id == active[0].id))
    session.add(SavedSearch(user_id=user.id, params={k: v for k, v in sf.items() if v}))
    await session.commit()
    await cb.answer("Obuna bo'ldingiz 🔔 Mos uy chiqishi bilan yozaman.", show_alert=True)


# ---------- Ko'rishga yozilish ----------

@router.callback_query(F.data.startswith("view:"))
async def view_start(cb: CallbackQuery, state: FSMContext, user: User):
    pid = int(cb.data.split(":")[1])
    await state.update_data(view_pid=pid)
    tz = ZoneInfo(get_env().timezone)
    today = datetime.now(tz).date()
    labels = ["Bugun", "Ertaga", "Indinga"]
    rows = [[(labels[i] if i < 3 else (today + timedelta(days=i)).strftime("%d.%m"),
              f"vday:{(today + timedelta(days=i)).isoformat()}") for i in range(j, j + 2)] for j in (0, 2)]
    await cb.message.answer("Qaysi kuni ko'rmoqchisiz?", reply_markup=ikb(rows))
    await cb.answer()


@router.callback_query(F.data.startswith("vday:"))
async def view_day(cb: CallbackQuery, state: FSMContext):
    day = cb.data.split(":", 1)[1]
    tz = ZoneInfo(get_env().timezone)
    now = datetime.now(tz)
    hours = [h for h in range(10, 20) if datetime.fromisoformat(f"{day}T{h:02d}:00").replace(tzinfo=tz) > now + timedelta(hours=1)]
    if not hours:
        return await cb.answer("Bu kun uchun bo'sh vaqt qolmadi, boshqa kunni tanlang", show_alert=True)
    rows = [[(f"{h}:00", f"vtime:{day}T{h:02d}:00") for h in hours[i:i + 4]] for i in range(0, len(hours), 4)]
    await cb.message.edit_text("Qulay vaqtni tanlang:", reply_markup=ikb(rows))
    await cb.answer()


@router.callback_query(F.data.startswith("vtime:"))
async def view_time(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User):
    await state.update_data(view_at=cb.data.split(":", 1)[1])
    await cb.answer()
    if user.phone:
        return await _finish_view(cb.message, state, session, user)
    await state.set_state(ViewFlow.phone)
    await cb.message.answer("Siz bilan bog'lanishimiz uchun telefon raqamingizni yuboring 👇", reply_markup=phone_kb())


@router.message(ViewFlow.phone)
async def view_phone(msg: Message, state: FSMContext, session: AsyncSession, user: User):
    phone = normalize_phone(msg.contact.phone_number if msg.contact else (msg.text or ""))
    if not phone:
        return await msg.answer("Raqam noto'g'ri. «📱 Raqamni yuborish» tugmasini bosing yoki +998901234567 ko'rinishida yozing.")
    user.phone = phone
    await session.commit()
    await _finish_view(msg, state, session, user)


async def _finish_view(msg: Message, state: FSMContext, session: AsyncSession, user: User):
    data = await state.get_data()
    await state.clear()
    tz = ZoneInfo(get_env().timezone)
    at = datetime.fromisoformat(data["view_at"]).replace(tzinfo=tz)
    lead = await create_lead(session, phone=user.phone, name=user.full_name, source="bot",
                             property_id=data["view_pid"], user_id=user.id,
                             note=f"Ko'rishga yozildi: {at:%d.%m %H:%M}")
    lead.stage = "viewing"
    session.add(Viewing(lead_id=lead.id, property_id=data["view_pid"], agent_id=lead.agent_id, scheduled_at=at))
    await session.commit()
    is_agent = (await session.execute(select(Agent.id).where(Agent.tg_id == user.tg_id))).first() is not None
    await msg.answer(
        f"✅ Yozildingiz: <b>{at:%d.%m.%Y, %H:%M}</b>\n\nAgentimiz manzil va tafsilotlarni aniqlashtirish uchun "
        "tez orada qo'ng'iroq qiladi.", reply_markup=main_menu(is_agent))


# ---------- Uy sotish arizasi ----------

@router.message(F.text == B_SELL)
async def sell_start(msg: Message, state: FSMContext):
    await state.set_state(SellFlow.about)
    await msg.answer("Uyingiz haqida qisqacha yozing: tuman, xonalar, maydon, qavat, kutilayotgan narx.",
                     reply_markup=cancel_kb())


@router.message(SellFlow.about, F.text)
async def sell_about(msg: Message, state: FSMContext, user: User, session: AsyncSession):
    await state.update_data(about=msg.text[:1000])
    if user.phone:
        return await _finish_sell(msg, state, session, user)
    await state.set_state(SellFlow.phone)
    await msg.answer("Telefon raqamingizni yuboring 👇", reply_markup=phone_kb())


@router.message(SellFlow.phone)
async def sell_phone(msg: Message, state: FSMContext, session: AsyncSession, user: User):
    phone = normalize_phone(msg.contact.phone_number if msg.contact else (msg.text or ""))
    if not phone:
        return await msg.answer("Raqam noto'g'ri, qayta yuboring.")
    user.phone = phone
    await session.commit()
    await _finish_sell(msg, state, session, user)


async def _finish_sell(msg: Message, state: FSMContext, session: AsyncSession, user: User):
    about = (await state.get_data()).get("about")
    await state.clear()
    await create_lead(session, phone=user.phone, name=user.full_name, source="bot", kind="sell",
                      user_id=user.id, note=about)
    is_agent = (await session.execute(select(Agent.id).where(Agent.tg_id == user.tg_id))).first() is not None
    await msg.answer("✅ Ariza qabul qilindi! Mutaxassisimiz siz bilan bog'lanib, uyingizni bepul baholab beradi.",
                     reply_markup=main_menu(is_agent))
