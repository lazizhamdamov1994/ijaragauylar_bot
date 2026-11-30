"""Agent uchun: e'lon qo'shish (rasm/video bilan), o'z e'lonlari, KPI, lid bosqichlari, moderatsiya."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, TelegramObject
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.bot.common import B_ADD, B_CANCEL, B_KPI, B_LEADS, B_MINE, B_TASKS, cancel_kb, ikb, lead_rows, main_menu
from nihol.cache import Q_CHANNEL, Q_MEDIA, bump_catalog, enqueue
from nihol.config import get_env
from nihol.models import Agent, Lead, Property, PropertyMedia, PropertyStatus, Task
from nihol.services import catalog, integrations, kpi
from nihol.services.leads import STAGE_LABELS, lead_score, month_bounds, set_next_action, set_stage
from nihol.services.settings import cfg
from nihol.services.tasks import STATUS_LABELS as TASK_STATUS
from nihol.services.tasks import local as task_local
from nihol.services.tasks import set_task_status, task_kb, task_text

router = Router(name="agent")


class IsAgent(BaseFilter):
    async def __call__(self, event: TelegramObject, agent: Agent | None = None) -> bool:
        return agent is not None


router.message.filter(IsAgent())
router.callback_query.filter(IsAgent())


class AddFlow(StatesGroup):
    deal = State()
    type = State()
    district = State()
    rooms = State()
    area = State()
    floor = State()
    price = State()
    rent_terms = State()
    landmark = State()
    description = State()
    owner = State()
    media = State()
    confirm = State()


def _num(text: str | None) -> float | None:
    t = (text or "").replace(" ", "").replace(",", ".").replace("$", "")
    try:
        return float(t)
    except ValueError:
        return None


@router.message(F.text == B_ADD)
async def add_start(msg: Message, state: FSMContext):
    await state.clear()
    await state.set_state(AddFlow.deal)
    await msg.answer("Yangi e'lon. Istalgan payt «✖️ Bekor qilish» bilan to'xtatish mumkin.", reply_markup=cancel_kb())
    await msg.answer("Bitim turi:", reply_markup=ikb([[("🏷 Sotuv", "ad:deal:sale"), ("🔑 Ijara", "ad:deal:rent")]]))


@router.callback_query(AddFlow.deal, F.data.startswith("ad:deal:"))
async def add_deal(cb: CallbackQuery, state: FSMContext):
    await state.update_data(deal=cb.data.split(":")[2])
    await state.set_state(AddFlow.type)
    await cb.message.edit_text("Turi:", reply_markup=ikb([[(v, f"ad:type:{k}")] for k, v in catalog.TYPE_LABELS.items()]))


@router.callback_query(AddFlow.type, F.data.startswith("ad:type:"))
async def add_type(cb: CallbackQuery, state: FSMContext):
    await state.update_data(prop_type=cb.data.split(":")[2])
    await state.set_state(AddFlow.district)
    d = await cfg("districts")
    await cb.message.edit_text("Tuman:", reply_markup=ikb(
        [[(x, f"ad:d:{x}") for x in d[i:i + 2]] for i in range(0, len(d), 2)]))


@router.callback_query(AddFlow.district, F.data.startswith("ad:d:"))
async def add_district(cb: CallbackQuery, state: FSMContext):
    await state.update_data(district=cb.data.split(":", 2)[2])
    data = await state.get_data()
    if data["prop_type"] in ("apartment", "house"):
        await state.set_state(AddFlow.rooms)
        await cb.message.edit_text("Xonalar soni:", reply_markup=ikb(
            [[(str(r), f"ad:r:{r}") for r in range(1, 5)], [(str(r), f"ad:r:{r}") for r in range(5, 9)]]))
    else:
        await state.set_state(AddFlow.area)
        await cb.message.edit_text("Maydon (m²) yoki yer uchun sotix: masalan «120» yoki «6 sotix»")


@router.callback_query(AddFlow.rooms, F.data.startswith("ad:r:"))
async def add_rooms(cb: CallbackQuery, state: FSMContext):
    await state.update_data(rooms=int(cb.data.split(":")[2]))
    await state.set_state(AddFlow.area)
    data = await state.get_data()
    hint = "Maydon m² va yer sotixda: masalan «180 / 6»" if data["prop_type"] == "house" else "Maydon (m²): masalan «72.5»"
    await cb.message.edit_text(hint)


@router.message(AddFlow.area)
async def add_area(msg: Message, state: FSMContext):
    data = await state.get_data()
    parts = (msg.text or "").lower().replace("sotix", "").replace("m²", "").replace("m2", "").split("/")
    first = _num(parts[0]) if parts else None
    if first is None or first <= 0:
        return await msg.answer("Raqam kiriting, masalan: 72.5")
    if data["prop_type"] == "land":
        await state.update_data(land_sotix=first)
    else:
        await state.update_data(area_m2=first, land_sotix=_num(parts[1]) if len(parts) > 1 else None)
    if data["prop_type"] == "apartment":
        await state.set_state(AddFlow.floor)
        return await msg.answer("Qavat / umumiy qavatlar: masalan «4/9»")
    await state.set_state(AddFlow.price)
    await msg.answer(price_prompt(data))


@router.message(AddFlow.floor)
async def add_floor(msg: Message, state: FSMContext):
    try:
        f, total = [int(x) for x in (msg.text or "").replace(" ", "").split("/")]
        assert 0 < f <= total <= 100
    except (ValueError, AssertionError):
        return await msg.answer("Ko'rinishi: 4/9")
    await state.update_data(floor=f, floors_total=total)
    await state.set_state(AddFlow.price)
    await msg.answer(price_prompt(await state.get_data()))


def price_prompt(data: dict) -> str:
    if data.get("deal") == "rent":
        return "Oylik ijara narxi ($): masalan «450»"
    return "Narx ($): masalan «85000»"


@router.message(AddFlow.price)
async def add_price(msg: Message, state: FSMContext):
    price = _num(msg.text)
    rent = (await state.get_data()).get("deal") == "rent"
    if not price or price < (30 if rent else 1000):
        return await msg.answer(price_prompt(await state.get_data()))
    await state.update_data(price_usd=int(price))
    if rent:
        await state.set_state(AddFlow.rent_terms)
        return await msg.answer("Depozit ($) va minimal muddat (oy): masalan «450 / 6».\nDepozit yo'q bo'lsa: «0 / 3»")
    await state.set_state(AddFlow.landmark)
    await msg.answer("Mo'ljal (saytda ochiq ko'rinadi): masalan «Novza metrosi yonida»")


@router.message(AddFlow.rent_terms, F.text)
async def add_rent_terms(msg: Message, state: FSMContext):
    parts = [_num(x) for x in msg.text.replace("oy", "").split("/")]
    if len(parts) != 2 or any(x is None or x < 0 for x in parts) or parts[1] > 60:
        return await msg.answer("Ko'rinishi: «450 / 6» (depozit $ / oy)")
    await state.update_data(deposit_usd=int(parts[0]), min_term_months=int(parts[1]) or None)
    await state.set_state(AddFlow.landmark)
    await msg.answer("Mo'ljal (saytda ochiq ko'rinadi): masalan «Novza metrosi yonida»")


@router.message(AddFlow.landmark, F.text)
async def add_landmark(msg: Message, state: FSMContext):
    await state.update_data(landmark=msg.text[:160])
    await state.set_state(AddFlow.description)
    await msg.answer("Tavsif: holati, ta'mir, hujjatlar, qulayliklar. Keyin lokatsiya ham yuborishingiz mumkin (ixtiyoriy).")


@router.message(AddFlow.description, F.location)
async def add_location(msg: Message, state: FSMContext):
    await state.update_data(lat=msg.location.latitude, lng=msg.location.longitude)
    await msg.answer("📍 Lokatsiya saqlandi. Endi tavsifni yozing.")


@router.message(AddFlow.description, F.text)
async def add_description(msg: Message, state: FSMContext):
    await state.update_data(description=msg.text[:3000])
    await state.set_state(AddFlow.owner)
    await msg.answer("Uy egasi ismi va telefoni (faqat adminlarga ko'rinadi): masalan «Akmal +998901234567»\n"
                     "Kerak bo'lmasa «-» yuboring.")


@router.message(AddFlow.owner, F.text)
async def add_owner(msg: Message, state: FSMContext):
    if msg.text.strip() != "-":
        parts = msg.text.rsplit(" ", 1)
        await state.update_data(owner_name=parts[0][:120] if len(parts) > 1 else None, owner_phone=parts[-1][:32])
    await state.set_state(AddFlow.media)
    await state.update_data(photos=[], videos=[])
    await msg.answer(f"Rasmlarni yuboring (albom bo'lishi mumkin, {await cfg('max_photos')} tagacha) va xohlasangiz "
                     "bitta video. Tugatgach «✅ Tayyor» ni bosing.", reply_markup=ikb([[("✅ Tayyor", "ad:media_done")]]))


@router.message(AddFlow.media, F.photo)
async def add_photo(msg: Message, state: FSMContext):
    data = await state.get_data()
    photos = data.get("photos", [])
    if len(photos) >= await cfg("max_photos"):
        return
    photos.append(msg.photo[-1].file_id)
    await state.update_data(photos=photos)
    if not msg.media_group_id or len(photos) % 5 == 1:
        await msg.answer(f"🖼 {len(photos)} ta rasm qabul qilindi", reply_markup=ikb([[("✅ Tayyor", "ad:media_done")]]))


@router.message(AddFlow.media, F.video)
async def add_video(msg: Message, state: FSMContext):
    max_mb, max_sec = await cfg("max_video_mb"), await cfg("max_video_sec")
    if (msg.video.file_size or 0) > max_mb * 1024 * 1024:
        return await msg.answer(f"Video {max_mb} MB dan katta. Qisqaroq yoki siqilgan video yuboring.")
    if (msg.video.duration or 0) > max_sec * 2:
        return await msg.answer(f"Video juda uzun (maksimal {max_sec} soniya).")
    await state.update_data(videos=[msg.video.file_id])
    await msg.answer("🎬 Video qabul qilindi", reply_markup=ikb([[("✅ Tayyor", "ad:media_done")]]))


@router.callback_query(AddFlow.media, F.data == "ad:media_done")
async def add_media_done(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if not data.get("photos"):
        return await cb.answer("Kamida bitta rasm kerak", show_alert=True)
    await state.set_state(AddFlow.confirm)
    await cb.message.answer(preview_text(data), reply_markup=confirm_kb(data))
    await cb.answer()


PROP_FIELDS = ("deal", "prop_type", "district", "rooms", "area_m2", "land_sotix", "floor", "floors_total", "price_usd",
               "landmark", "description", "deposit_usd", "min_term_months")
# Tasdiqlash bosqichidagi "ha/yo'q" tugmalar: (kalit, matn, faqat qaysi bitim uchun)
TOGGLES = [("mortgage", "🏦 Ipoteka mumkin", "sale"), ("furnished", "🛋 Mebel bilan", None),
           ("utilities_included", "💡 Kommunal narxda", "rent"), ("pets_allowed", "🐾 Uy hayvoni mumkin", "rent")]


def _fields(data: dict) -> dict:
    out = {k: data.get(k) for k in PROP_FIELDS}
    out["deal"] = out["deal"] or "sale"
    return out


def _draft(data: dict) -> Property:
    p = Property(**_fields(data), status="draft", price_negotiable=True,
                 **{k: bool(data.get(k)) for k, _, only in TOGGLES if only in (None, data.get("deal"))})
    p.media = []
    return p


def preview_text(data: dict) -> str:
    text = catalog.caption(_draft(data), "", with_link=False).replace("🆔 #None", "")
    return f"{text}\n\n🖼 {len(data['photos'])} rasm, 🎬 {len(data.get('videos', []))} video"


def confirm_kb(data: dict):
    toggles = [(("✅ " if data.get(k) else "▫️ ") + label, f"ad:tg:{k}")
               for k, label, only in TOGGLES if only in (None, data.get("deal"))]
    return ikb([[("✅ Saqlash", "ad:save"), ("✖️ Bekor", "ad:cancel")]] + [toggles[i:i + 2] for i in range(0, len(toggles), 2)])


@router.callback_query(AddFlow.confirm, F.data.startswith("ad:tg:"))
async def add_toggle(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":")[2]
    data = await state.get_data()
    if key not in {k for k, _, _ in TOGGLES}:
        return await cb.answer()
    data[key] = not data.get(key, False)
    await state.update_data({key: data[key]})
    await cb.message.edit_text(preview_text(data), reply_markup=confirm_kb(data))
    await cb.answer()


@router.callback_query(AddFlow.confirm, F.data == "ad:cancel")
async def add_cancel(cb: CallbackQuery, state: FSMContext, agent: Agent):
    await state.clear()
    await cb.message.answer("E'lon bekor qilindi.", reply_markup=main_menu(True))
    await cb.answer()


@router.callback_query(AddFlow.confirm, F.data == "ad:save")
async def add_save(cb: CallbackQuery, state: FSMContext, session: AsyncSession, agent: Agent, bot: Bot):
    data = await state.get_data()
    await state.clear()
    moderate = await cfg("require_moderation") and not agent.is_admin
    p = Property(
        **_fields(data), **{k: data.get(k) for k in ("lat", "lng", "owner_name", "owner_phone")},
        **{k: bool(data.get(k)) for k, _, only in TOGGLES if only in (None, data.get("deal", "sale"))},
        agent_id=agent.id,
        status=PropertyStatus.moderation.value if moderate else PropertyStatus.published.value,
        published_at=None if moderate else datetime.now(UTC),
    )
    p.title = catalog.headline(p)
    for i, fid in enumerate(data["photos"]):
        p.media.append(PropertyMedia(kind="photo", position=i, src_file_id=fid))
    for fid in data.get("videos", []):
        p.media.append(PropertyMedia(kind="video", position=100, src_file_id=fid))
    session.add(p)
    await session.commit()
    for m in p.media:
        await enqueue(Q_MEDIA, {"media_id": m.id})
    await bump_catalog()
    await integrations.property_event(p, None)
    await cb.message.answer(
        f"✅ E'lon #{p.id} saqlandi. Rasmlar qayta ishlanmoqda (watermark, siqish)."
        + ("\n⏳ Admin tasdiqlagach saytda va kanalda chiqadi." if moderate else "\n🌐 Saytda chiqdi, kanalga navbat bo'yicha joylanadi."),
        reply_markup=main_menu(True))
    if moderate:
        from nihol.cache import notify
        await notify(f"🆕 Moderatsiya ({catalog.DEAL_LABELS[p.deal]}): <b>#{p.id}</b> {escape(p.title)}, {catalog.price_text(p)}\n"
                     f"Agent: {escape(agent.full_name)}", chat_id=None, buttons=f"mod:{p.id}", to="moderation")
    await cb.answer()


# ---------- Mening e'lonlarim ----------

@router.message(F.text == B_MINE)
async def my_props(msg: Message, session: AsyncSession, agent: Agent):
    rows = (await session.execute(
        select(Property).where(Property.agent_id == agent.id, Property.status != "archived")
        .order_by(Property.updated_at.desc()).limit(30))).unique().scalars().all()
    if not rows:
        return await msg.answer("Sizda e'lonlar yo'q. «➕ E'lon qo'shish» ni bosing.")
    await msg.answer("Sizning e'lonlaringiz (holatini o'zgartirish uchun bosing):", reply_markup=ikb(
        [[(f"{catalog.status_label(p)} · #{p.id} {catalog.price_text(p)} · {p.district}"[:60],
           f"my:{p.id}")] for p in rows]))


@router.callback_query(F.data.startswith("my:"))
async def my_prop(cb: CallbackQuery, session: AsyncSession, agent: Agent):
    p = await session.get(Property, int(cb.data.split(":")[1]))
    if not p or (p.agent_id != agent.id and not agent.is_admin):
        return await cb.answer("Ruxsat yo'q", show_alert=True)
    await cb.message.answer(
        f"#{p.id} {escape(catalog.headline(p))} ({catalog.DEAL_LABELS[p.deal]})\nHolati: <b>{catalog.status_label(p)}</b>\n"
        f"👁 {p.views_count} ko'rish · 📣 kanalda {p.post_count} marta",
        reply_markup=ikb([[("🟢 " + ("Ijarada" if p.is_rent else "Sotuvda"), f"ps:{p.id}:published"),
                           ("⏳ Bron", f"ps:{p.id}:reserved")],
                          [("✅ " + ("Ijaraga berildi" if p.is_rent else "Sotildi"), f"ps:{p.id}:sold"),
                           ("🗄 Arxiv", f"ps:{p.id}:archived")]]))
    await cb.answer()


@router.callback_query(F.data.startswith("ps:"))
async def prop_status(cb: CallbackQuery, session: AsyncSession, agent: Agent):
    _, pid, status = cb.data.split(":")
    p = await session.get(Property, int(pid))
    if not p or (p.agent_id != agent.id and not agent.is_admin):
        return await cb.answer("Ruxsat yo'q", show_alert=True)
    if p.status == "moderation" and not agent.is_admin:
        return await cb.answer("E'lon hali tasdiqlanmagan", show_alert=True)
    now = datetime.now(UTC)
    old, p.status = p.status, status
    if status == "published" and not p.published_at:
        p.published_at = now
    if status == "sold":
        p.sold_at = now
    await session.commit()
    await bump_catalog()
    await integrations.property_event(p, old)
    if status == "sold":
        await enqueue(Q_CHANNEL, {"property_id": p.id, "action": "sold"})
    await cb.answer(f"Holat: {catalog.status_label(p)}", show_alert=True)


# ---------- Moderatsiya (faqat adminlar) ----------

@router.callback_query(F.data.startswith("mod:"))
async def moderate(cb: CallbackQuery, session: AsyncSession, agent: Agent):
    if not agent.is_admin:
        return await cb.answer("Faqat admin", show_alert=True)
    _, pid, action = cb.data.split(":")
    p = await session.get(Property, int(pid))
    if not p or p.status != "moderation":
        return await cb.answer("Allaqachon ko'rib chiqilgan")
    old = p.status
    if action == "ok":
        p.status, p.published_at = "published", datetime.now(UTC)
    else:
        p.status = "draft"
    await session.commit()
    await bump_catalog()
    await integrations.property_event(p, old)
    verdict = "✅ Tasdiqlandi" if action == "ok" else "↩️ Qaytarildi"
    await cb.message.edit_text(f"{cb.message.html_text}\n\n<b>{verdict}</b> — {escape(agent.full_name)}")
    if p.agent and p.agent.tg_id and p.agent_id != agent.id:
        from nihol.cache import notify
        await notify(f"E'lon #{p.id}: {verdict}", chat_id=p.agent.tg_id)
    await cb.answer(verdict)


# ---------- Lidlar: bosqich, rad sababi, keyingi qadam ----------

NEXT_PRESETS = {  # tugma kodi: (matn, (kun qo'shish, soat))
    "eve": ("Bugun kechqurun qayta qo'ng'iroq", (0, 18)),
    "tom": ("Ertaga qo'ng'iroq", (1, 10)),
    "d3": ("3 kundan keyin qayta aloqa", (3, 10)),
    "w1": ("1 haftadan keyin qayta aloqa", (7, 10)),
}


def next_kb(lead_id: int):
    items = [(text, f"nx:{lead_id}:{code}") for code, (text, _) in NEXT_PRESETS.items()]
    return ikb([items[0:2], items[2:4]])


def lead_card_text(lead: Lead) -> str:
    score, label = lead_score(lead)
    lines = [f"<b>Lid #{lead.id}</b> · {label} ({score})", f"👤 {escape(lead.name or '—')} · 📞 {lead.phone}",
             f"Bosqich: <b>{STAGE_LABELS[lead.stage]}</b>"]
    if lead.property:
        lines.append(f"🏠 #{lead.property.id} {escape(catalog.headline(lead.property))} — {catalog.price_text(lead.property)}")
    if lead.note:
        lines.append(f"💬 {escape(lead.note[:300])}")
    if lead.next_action_at:
        lines.append(f"⏭ {escape(lead.next_action or '')} — {task_local(lead.next_action_at)}")
    return "\n".join(lines)


def lead_kb(lead: Lead):
    return ikb(lead_rows(lead.id))


async def _own_lead(cb: CallbackQuery, session: AsyncSession, agent: Agent, lead_id: int) -> Lead | None:
    lead = await session.get(Lead, lead_id)
    if not lead:
        await cb.answer("Lid topilmadi")
        return None
    if lead.agent_id not in (None, agent.id) and not agent.is_admin:
        await cb.answer("Bu lid boshqa agentga biriktirilgan", show_alert=True)
        return None
    if lead.agent_id is None:
        lead.agent_id = agent.id
    return lead


@router.callback_query(F.data.startswith("lead:"))
async def lead_stage(cb: CallbackQuery, session: AsyncSession, agent: Agent):
    _, lid, stage = cb.data.split(":")
    lead = await _own_lead(cb, session, agent, int(lid))
    if not lead or stage not in STAGE_LABELS:
        return
    if stage == "lost":  # rad etishdan oldin sababini so'raymiz (tahlil uchun)
        reasons = await cfg("lost_reasons")
        await session.commit()
        await cb.message.answer(f"Lid #{lead.id} nima sababdan rad etildi?", reply_markup=ikb(
            [[(r, f"lr:{lead.id}:{i}")] for i, r in enumerate(reasons)]))
        return await cb.answer()
    await set_stage(session, lead, stage, agent.id)
    if stage in ("contacted", "viewing", "negotiation") and await cfg("next_action_required"):
        await cb.message.answer(f"Lid #{lead.id}: <b>{STAGE_LABELS[stage]}</b>. Keyingi qadam qachon?",
                                reply_markup=next_kb(lead.id))
    await cb.answer(f"Bosqich: {STAGE_LABELS[stage]}", show_alert=stage == "won")


@router.callback_query(F.data.startswith("lr:"))
async def lead_lost(cb: CallbackQuery, session: AsyncSession, agent: Agent):
    _, lid, idx = cb.data.split(":")
    lead = await _own_lead(cb, session, agent, int(lid))
    if not lead:
        return
    reasons = await cfg("lost_reasons")
    reason = reasons[int(idx)] if idx.isdigit() and int(idx) < len(reasons) else "Boshqa"
    await set_stage(session, lead, "lost", agent.id, lost_reason=reason)
    await cb.message.edit_text(f"Lid #{lead.id}: ❌ rad etildi — {escape(reason)}")
    await cb.answer()


@router.callback_query(F.data.startswith("nxq:"))
async def next_ask(cb: CallbackQuery):
    lead_id = int(cb.data.split(":")[1])
    await cb.message.answer(f"Lid #{lead_id}: keyingi qadam qachon?", reply_markup=next_kb(lead_id))
    await cb.answer()


@router.callback_query(F.data.startswith("nx:"))
async def next_set(cb: CallbackQuery, session: AsyncSession, agent: Agent):
    _, lid, code = cb.data.split(":")
    lead = await _own_lead(cb, session, agent, int(lid))
    if not lead or code not in NEXT_PRESETS:
        return
    text, (days, hour) = NEXT_PRESETS[code]
    tz = ZoneInfo(get_env().timezone)
    local_now = datetime.now(tz)
    at = (local_now + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    if at <= local_now:
        at = local_now + timedelta(hours=1)
    await set_next_action(session, lead, text, at.astimezone(UTC), agent.id)
    await cb.message.edit_text(f"Lid #{lead.id}: ⏭ {text} — <b>{at:%d.%m %H:%M}</b>. O'z vaqtida eslataman.")
    await cb.answer()


@router.message(F.text == B_LEADS)
async def my_leads(msg: Message, session: AsyncSession, agent: Agent):
    rows = (await session.execute(select(Lead).where(
        Lead.agent_id == agent.id, Lead.stage.not_in(("won", "lost"))).order_by(Lead.created_at.desc()).limit(40))).unique().scalars().all()
    if not rows:
        return await msg.answer("Ochiq lidlaringiz yo'q 👍")
    now = datetime.now(UTC)
    rows = sorted(rows, key=lambda x: -lead_score(x, now)[0])[:20]
    await msg.answer(f"🔥 Ochiq lidlar: <b>{len(rows)}</b> (avval issiqlari)", reply_markup=ikb(
        [[(f"{lead_score(x, now)[1].split()[0]} #{x.id} {x.phone} · {STAGE_LABELS[x.stage]}"
           + (" ⏰" if x.next_action_at and x.next_action_at < now else ""), f"ml:{x.id}")] for x in rows]))


@router.callback_query(F.data.startswith("ml:"))
async def my_lead_card(cb: CallbackQuery, session: AsyncSession, agent: Agent):
    lead = await _own_lead(cb, session, agent, int(cb.data.split(":")[1]))
    if not lead:
        return
    await cb.message.answer(lead_card_text(lead), reply_markup=lead_kb(lead))
    await cb.answer()


# ---------- Topshiriqlar ----------

@router.message(F.text == B_TASKS)
async def my_tasks(msg: Message, session: AsyncSession, agent: Agent):
    tasks = (await session.execute(select(Task).where(
        Task.assignee_id == agent.id, Task.status.in_(("open", "in_progress")))
        .order_by(Task.due_at.asc().nulls_last()).limit(20))).unique().scalars().all()
    if not tasks:
        return await msg.answer("Ochiq topshiriqlar yo'q ✅")
    now = datetime.now(UTC)
    for t in tasks:
        head = "⏰ Muddati o'tgan topshiriq" if t.is_overdue(now) else ("⏳ Jarayonda" if t.status == "in_progress" else "📌 Topshiriq")
        await msg.answer(task_text(t, head), reply_markup=ikb(task_kb(t)))


@router.callback_query(F.data.startswith("task:"))
async def task_action(cb: CallbackQuery, session: AsyncSession, agent: Agent):
    _, tid, status = cb.data.split(":")
    t = await session.get(Task, int(tid))
    if not t:
        return await cb.answer("Topshiriq topilmadi", show_alert=True)
    if t.assignee_id != agent.id and not agent.can_manage:
        return await cb.answer("Bu topshiriq sizga berilmagan", show_alert=True)
    if not t.is_open:
        return await cb.answer(f"Allaqachon: {TASK_STATUS[t.status]}", show_alert=True)
    await set_task_status(session, t, status, agent)
    mark = "✅ Bajarildi" if status == "done" else "⏳ Jarayonda"
    await cb.message.edit_text(f"{cb.message.html_text}\n\n<b>{mark}</b>",
                               reply_markup=None if status == "done" else cb.message.reply_markup)
    await cb.answer(mark)


# ---------- KPI ----------

@router.message(F.text == B_KPI)
async def my_kpi(msg: Message, session: AsyncSession, agent: Agent):
    start, end = month_bounds()
    rows = await kpi.agent_kpis(session, start, end)
    mine = [r for r in rows if r["agent"].id == agent.id]
    if not mine:
        return await msg.answer("Bu oy uchun ma'lumot hali yo'q")
    r = mine[0]
    place = rows.index(r) + 1

    def line(label: str, value, plan, target) -> str:
        bar = ""
        if plan is not None:
            filled = min(10, plan // 10)
            bar = f"\n   {'▰' * filled}{'▱' * (10 - filled)} {plan}% (reja {target})"
        return f"{label}: <b>{value}</b>{bar}"

    speed = r["components"]["speed"]
    await msg.answer("\n".join([
        f"📊 <b>{start:%m.%Y}</b> — {escape(agent.full_name)}",
        f"🏅 KPI ball: <b>{r['score'] if r['score'] is not None else '—'}</b> ({r['grade_label']}) · reytingda {place}-o'rin", "",
        line("✅ Bitimlar", r["deals"], r["plan_deals"], agent.target_deals),
        line("🏠 Ko'rsatuvlar", r["viewings"], r["plan_viewings"], agent.target_viewings),
        line("🆕 Yangi obyektlar", r["listings"], r["plan_listings"], agent.target_listings),
        f"🔥 Lidlar: <b>{r['contacted']}/{r['leads']}</b> bilan bog'lanilgan", "",
        f"⚡ O'rtacha javob: <b>{r['avg_response_min'] if r['avg_response_min'] is not None else '—'}</b> daq"
        + (f" · SLA {speed}%" if speed is not None else ""),
        f"🗂 Topshiriqlar o'z vaqtida: <b>{r['tasks_on_time']}/{r['tasks_due']}</b>"
        + (f" · ⚠️ {r['tasks_overdue']} kechikkan" if r["tasks_overdue"] else ""),
        f"🎯 Konversiya: <b>{r['conversion'] if r['conversion'] is not None else '—'}%</b>",
        f"💵 Savdo: <b>{catalog.money(r['revenue'])} $</b> · komissiya: <b>{catalog.money(r['commission'])} $</b>",
    ]))


@router.message(F.text == B_CANCEL)
async def agent_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer("Bekor qilindi.", reply_markup=main_menu(True))
