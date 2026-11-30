"""Telegram ulanishlarini tekshirish: token, kanallar, guruhlar (admin panel -> Sozlamalar -> Tekshirish).

Hech qanday xabar yubormaydi — faqat getMe, getChat va getChatMember so'rovlari.
"""
from __future__ import annotations

from aiogram import Bot

from nihol.services import settings as st
from nihol.services.roles import CHAT_SLOTS


async def check_connections() -> list[dict]:
    values = await st.load_all(force=True)
    token = values.get("bot_token")
    out: list[dict] = []
    if not token:
        return [{"label": "Bot token", "ok": False, "text": "Kiritilmagan. @BotFather dan oling va shu yerga yozing."}]
    bot = Bot(token)
    try:
        try:
            me = await bot.get_me()
        except Exception as e:  # noqa: BLE001
            return [{"label": "Bot token", "ok": False, "text": f"Telegram tokenni qabul qilmadi: {str(e)[:160]}"}]
        out.append({"label": "Bot token", "ok": True, "text": f"@{me.username} ({me.full_name})"})
        if values.get("bot_username") != me.username:
            await st.save({"bot_username": me.username})
            out.append({"label": "Bot username", "ok": True, "text": f"Avtomatik yozildi: {me.username}"})
        for key, label, purpose in CHAT_SLOTS:
            chat_id = values.get(key)
            if not chat_id:
                out.append({"label": label, "ok": None, "text": f"Sozlanmagan — {purpose.lower()}."})
                continue
            try:
                chat = await bot.get_chat(chat_id)
                member = await bot.get_chat_member(chat.id, me.id)
                status = getattr(member.status, "value", member.status)
                title = chat.title or chat.username or str(chat.id)
                if key.startswith("channel"):
                    ok = status == "administrator" and bool(getattr(member, "can_post_messages", False))
                    text = f"«{title}» — " + ("bot admin, post joylay oladi" if ok else
                                              "bot admin emas yoki «Xabar joylash» huquqi yo'q")
                else:
                    ok = status in ("member", "administrator", "creator")
                    text = f"«{title}» — " + ("bot guruhda" if ok else f"bot guruhda emas ({status})")
                out.append({"label": label, "ok": ok, "text": text})
            except Exception as e:  # noqa: BLE001
                out.append({"label": label, "ok": False,
                            "text": f"Topilmadi ({str(e)[:100]}). Botni shu chatga qo'shing yoki ID'ni tekshiring."})
    finally:
        await bot.session.close()
    return out
