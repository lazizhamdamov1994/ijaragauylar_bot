"""Ulanishlarni bot orqali sozlash — ID raqamlarni qo'lda qidirish shart emas.

  • Xodim taklif havolasi:  t.me/<bot>?start=staff_<kod>  — bosilsa Telegram ID xodimga o'zi biriktiriladi.
  • Bot guruh yoki kanalga qo'shilsa — rahbar/adminlarga "bu chat nima uchun?" tugmalari bilan xabar keladi.
  • Kanaldan postni botga forward qilsangiz — o'sha kanalni ulash tugmalari chiqadi.
  • Guruhda /chatid — guruh ID'sini ko'rsatadi.
  • Oddiy guruh supergroup'ga aylanib ID o'zgarsa — sozlamalar avtomatik yangilanadi.
"""
from __future__ import annotations

from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.types import CallbackQuery, ChatMemberUpdated, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.bot.common import forget_agent_cache, ikb, main_menu
from nihol.cache import notify
from nihol.models import Agent
from nihol.services import settings as st
from nihol.services.roles import CHAT_SLOTS, ROLE_LABELS

router = Router(name="setup")

GROUP_SLOTS = [i for i, (k, _, _) in enumerate(CHAT_SLOTS) if not k.startswith("channel")]
CHANNEL_SLOTS = [i for i, (k, _, _) in enumerate(CHAT_SLOTS) if k.startswith("channel")]


def slots_kb(chat_id: int, is_channel: bool):
    idx = CHANNEL_SLOTS if is_channel else GROUP_SLOTS
    rows = [[(CHAT_SLOTS[i][1], f"cs:{i}:{chat_id}")] for i in idx]
    rows.append([("✖️ Hech biri", "cs:x:0")])
    return [[(t, d) for t, d in row] for row in rows]


def is_manager(agent: Agent | None) -> bool:
    return bool(agent and agent.is_active and agent.can_manage)


# ---------- Xodim taklif havolasi ----------

@router.message(CommandStart(deep_link=True, magic=F.args.startswith("staff_")))
async def staff_join(msg: Message, command: CommandObject, session: AsyncSession):
    code = command.args.split("_", 1)[1]
    staff = (await session.execute(select(Agent).where(Agent.invite_code == code))).scalars().first()
    if not staff or not staff.is_active:
        return await msg.answer("Taklif havolasi eskirgan yoki noto'g'ri. Rahbaringizdan yangi havola so'rang.")
    taken = (await session.execute(select(Agent).where(Agent.tg_id == msg.from_user.id, Agent.id != staff.id))).scalars().first()
    if taken:
        return await msg.answer(f"Bu Telegram akkaunt allaqachon «{escape(taken.full_name)}» xodimiga biriktirilgan.")
    staff.tg_id, staff.invite_code = msg.from_user.id, None
    await session.commit()
    forget_agent_cache()
    await msg.answer(
        f"✅ Xush kelibsiz, <b>{escape(staff.full_name)}</b>!\nLavozim: <b>{ROLE_LABELS.get(staff.role, staff.role)}</b>.\n\n"
        "Endi bot sizga lidlar, topshiriqlar va eslatmalarni yuboradi.", reply_markup=main_menu(True))
    await notify(f"👔 Xodim botga ulandi: <b>{escape(staff.full_name)}</b> ({ROLE_LABELS.get(staff.role, staff.role)})")


# ---------- Bot guruh/kanalga qo'shildi ----------

@router.my_chat_member()
async def bot_added(event: ChatMemberUpdated):
    chat = event.chat
    if chat.type == "private":
        return
    status = getattr(event.new_chat_member.status, "value", event.new_chat_member.status)
    old = getattr(event.old_chat_member.status, "value", event.old_chat_member.status)
    if status not in ("member", "administrator") or old == status:
        return
    is_channel = chat.type == "channel"
    kind = "kanaliga" if is_channel else "guruhiga"
    text = (f"🤖 Bot «<b>{escape(chat.title or str(chat.id))}</b>» {kind} qo'shildi ({status}).\n"
            f"ID: <code>{chat.id}</code>\n\nBu {'kanal' if is_channel else 'guruh'} nima uchun ishlatilsin?")
    if is_channel and status != "administrator":
        text += "\n\n⚠️ Kanalga post joylash uchun bot <b>admin</b> bo'lishi va «Xabar joylash» huquqi yoqilgan bo'lishi kerak."
    await notify(text, kb=slots_kb(chat.id, is_channel))


@router.message(Command("chatid"), F.chat.type.in_({"group", "supergroup"}))
async def chat_id_cmd(msg: Message):
    await msg.reply(f"Bu guruh ID'si: <code>{msg.chat.id}</code>")


@router.message(StateFilter(None), F.chat.type == "private", F.forward_origin.type == "channel")
async def forwarded_channel(msg: Message, agent: Agent | None):
    if not is_manager(agent):
        return
    ch = msg.forward_origin.chat
    await msg.answer(f"📢 Kanal: «<b>{escape(ch.title or '')}</b>»\nID: <code>{ch.id}</code>\n\nShu kanalni ulaymi?",
                     reply_markup=ikb(slots_kb(ch.id, True)))


@router.callback_query(F.data.startswith("cs:"))
async def set_slot(cb: CallbackQuery, agent: Agent | None, bot: Bot):
    if not is_manager(agent):
        return await cb.answer("Faqat rahbar yoki admin ulashi mumkin", show_alert=True)
    _, idx, chat_id = cb.data.split(":", 2)
    if idx == "x":
        await cb.message.edit_text(cb.message.html_text + "\n\n<i>Ulanmadi.</i>")
        return await cb.answer()
    key, label, _ = CHAT_SLOTS[int(idx)]
    await st.save({key: chat_id})
    note = ""
    try:  # bot u yerda yoza oladimi — darhol tekshiramiz
        me = await bot.me()
        member = await bot.get_chat_member(int(chat_id), me.id)
        status = getattr(member.status, "value", member.status)
        if key.startswith("channel") and not (status == "administrator" and getattr(member, "can_post_messages", False)):
            note = "\n⚠️ Bot kanalda admin emas yoki «Xabar joylash» huquqi yo'q — postlar chiqmaydi."
    except Exception as e:  # noqa: BLE001 — foydalanuvchiga sababini ko'rsatamiz
        note = f"\n⚠️ Tekshirib bo'lmadi: {escape(str(e))[:120]}"
    await cb.message.edit_text(f"{cb.message.html_text}\n\n✅ <b>{label}</b> sifatida ulandi — {escape(agent.full_name)}{note}")
    await cb.answer("Saqlandi")


# ---------- Guruh supergroup'ga aylandi (ID o'zgardi) ----------

@router.message(F.migrate_to_chat_id)
async def group_migrated(msg: Message):
    values = await st.load_all(force=True)
    changes = {k: str(msg.migrate_to_chat_id) for k, _, _ in CHAT_SLOTS if str(values.get(k) or "") == str(msg.chat.id)}
    if changes:
        await st.save(changes)
        await notify(f"ℹ️ «{escape(msg.chat.title or '')}» guruhi supergroup'ga aylandi, ID yangilandi: "
                     f"<code>{msg.migrate_to_chat_id}</code>")
