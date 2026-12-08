"""
Kunlik "Omad g'ildiragi" o'yini - har kuni kanalga post joylanadi, obunachi
tugmani bosib botga o'tadi va BEPUL yutuq (1 marta ko'rish / 1, 5 yoki 30
kunlik Limit) yutib olish imkoniga ega bo'ladi. Maqsad - obunachilarni
muntazam jonlantirish, botdan foydalanish faolligini oshirish va uy
egalarining e'lonlari tezroq ijarachilarga topshirilishi.

MUHIM: haqiqiy yutuq aniqlash mantig'i (kvota qoidalari, ehtimollik)
common/lucky_wheel.py'da - bot BILAN veb WebApp (web/wheel_page.py)
IKKALASI ham AYNAN SHU bitta funksiyani chaqiradi, shuning uchun qoidalar
hech qachon ikki joyda ikki xil bo'lib qolmaydi. Yutuq - mavjud
`subscriptions` (Limit) jadvalidan foydalanadi (grant_bonus_subscription_days),
shuning uchun bot/sayt/admin panelning BARCHA joylarida darhol ishlay boshlaydi.
"""
import logging
from datetime import datetime, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update, WebAppInfo
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from common.config import CHANNEL_ID
from common.lucky_wheel import PRIZE_LABELS

from bot.constants import *  # noqa: F401,F403
from bot.db import *  # noqa: F401,F403
from bot.helpers import *  # noqa: F401,F403

logger = logging.getLogger(__name__)


def _today_tashkent() -> str:
    return datetime.now(TASHKENT_TZ).strftime("%Y-%m-%d")


async def omadpost_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin buyrug'i: /omadpost - kunlik "Omad g'ildiragi" postini
    rejadagi vaqtni kutmasdan, HOZIR qo'lda kanalga joylaydi (sinov yoki
    rejadagi post negadir o'tkazib yuborilgan holatlar uchun)."""
    if not is_admin(update.effective_user.id):
        return
    if not CHANNEL_ID:
        await update.message.reply_text("⚠️ CHANNEL_ID sozlanmagan.")
        return
    await job_post_lucky_wheel(context, force=True)
    await update.message.reply_text("✅ Omad g'ildiragi posti kanalga joylandi.")


async def job_post_lucky_wheel(context: ContextTypes.DEFAULT_TYPE, force: bool = False) -> None:
    """Har kuni kanalga yangi o'yin postini joylaydi (admin sozlagan
    soatda) - tugma https://t.me/BOT?start=wheel_<bugungi-sana> havolasiga
    olib boradi. `force=True` - /omadpost orqali qo'lda chaqirilganda
    "yoqilgan/o'chirilgan" sozlamasini e'tiborsiz qoldirib, baribir
    joylaydi (sinov uchun)."""
    if not CHANNEL_ID:
        return
    if not force and (get_setting("lucky_wheel_enabled", "1") or "1") != "1":
        return
    today = _today_tashkent()
    attempts = int(get_setting("lucky_wheel_attempts_per_day", "3") or "3")
    text = (
        "\U0001F3B0 <b>Kunlik Omad g'ildiragi!</b>\n\n"
        f"Bugun ham omadingizni sinab ko'ring — har bir foydalanuvchiga <b>{attempts} marta</b> urinish beriladi.\n"
        "Yutuq — bepul telefon ko'rish yoki BEPUL Limit (1, 5 yoki 30 kunlik)! \U0001F381\n\n"
        "Pastdagi tugmani bosing \U0001F447"
    )
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(
        "\U0001F3B0 Omadimni sinash", url=f"https://t.me/{context.bot.username}?start=wheel_{today}",
    )]])
    try:
        await context.bot.send_message(CHANNEL_ID, text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
    except Exception:
        logger.exception("Omad g'ildiragi postini kanalga joylashda xatolik")


async def omadgoliblar_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin buyrug'i: /omadgoliblar - kun yakunidagi (23:45) g'oliblar
    postini rejadagi vaqtni kutmasdan, HOZIR kanalga joylaydi (sinov
    uchun)."""
    if not is_admin(update.effective_user.id):
        return
    if not CHANNEL_ID:
        await update.message.reply_text("⚠️ CHANNEL_ID sozlanmagan.")
        return
    today = _today_tashkent()
    winners = get_lucky_wheel_winners(today)
    if not winners:
        await update.message.reply_text(
            "ℹ️ Bugun hali hech kim yutuq yutmagan - joylash uchun g'olib yo'q."
        )
        return
    await job_announce_lucky_wheel_winners(context)
    await update.message.reply_text(f"✅ G'oliblar posti kanalga joylandi ({len(winners)} ta g'olib).")


async def job_announce_lucky_wheel_winners(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Kun yakunida (admin postni qaysi soatda joylashidan qat'iy nazar,
    kechqurun bir marta) shu kungi BARCHA g'oliblarni BITTA postda e'lon
    qiladi - har bir yutuqni alohida e'lon qilish kanalni to'ldirib
    yuboradi, shuning uchun bitta umumiy post ma'qul."""
    if not CHANNEL_ID:
        return
    today = _today_tashkent()
    winners = get_lucky_wheel_winners(today)
    if not winners:
        return
    lines = ["\U0001F3C6 <b>Bugungi Omad g'ildiragi g'oliblari:</b>\n"]
    for w in winners:
        name = esc((w.get("full_name") or "").strip() or (f"@{w['username']}" if w.get("username") else "Foydalanuvchi"))
        label = PRIZE_LABELS.get(w.get("prize_type"), f"{w['prize_days']} kunlik Limit")
        lines.append(f"\U0001F389 {name} — <b>{label}</b>")
    lines.append("\nErtaga SIZ ham g'olib bo'lishingiz mumkin — kanaldagi yangi postni kuzatib boring! \U0001F3B0")
    try:
        await context.bot.send_message(CHANNEL_ID, "\n".join(lines), parse_mode=ParseMode.HTML)
    except Exception:
        logger.exception("G'oliblar postini kanalga joylashda xatolik")


async def omadreyting_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin buyrug'i: /omadreyting - haftalik g'oliblar reytingi postini
    rejadagi vaqtni kutmasdan, HOZIR kanalga joylaydi (sinov uchun)."""
    if not is_admin(update.effective_user.id):
        return
    if not CHANNEL_ID:
        await update.message.reply_text("⚠️ CHANNEL_ID sozlanmagan.")
        return
    since = (datetime.now(TASHKENT_TZ) - timedelta(days=7)).strftime("%Y-%m-%d")
    board = get_lucky_wheel_leaderboard(since)
    if not board:
        await update.message.reply_text("ℹ️ So'nggi 7 kunda hali g'olib yo'q - reyting posti uchun ma'lumot yetarli emas.")
        return
    await job_post_lucky_wheel_leaderboard(context, force=True)
    await update.message.reply_text(f"✅ Haftalik reyting posti kanalga joylandi ({len(board)} ta foydalanuvchi).")


async def job_post_lucky_wheel_leaderboard(context: ContextTypes.DEFAULT_TYPE, force: bool = False) -> None:
    """Har hafta DUSHANBA kuni kanalga so'nggi 7 kunlik ENG KO'P yutgan
    foydalanuvchilar reytingini joylaydi - ijtimoiy isbot (social proof)
    yaratib, o'yinga qaytib kelishni rag'batlantiradi."""
    if not CHANNEL_ID:
        return
    if not force and (get_setting("lucky_wheel_enabled", "1") or "1") != "1":
        return
    since = (datetime.now(TASHKENT_TZ) - timedelta(days=7)).strftime("%Y-%m-%d")
    board = get_lucky_wheel_leaderboard(since)
    if not board:
        return
    medals = ["\U0001F947", "\U0001F948", "\U0001F949"]
    lines = ["\U0001F3C6 <b>Haftalik Omad g'ildiragi reytingi!</b>\n", "So'nggi 7 kunda eng ko'p yutgan foydalanuvchilar:\n"]
    for i, row in enumerate(board):
        name = esc((row.get("full_name") or "").strip() or (f"@{row['username']}" if row.get("username") else "Foydalanuvchi"))
        mark = medals[i] if i < len(medals) else f"{i + 1}."
        lines.append(f"{mark} {name} — <b>{row['total_days']} kun</b> ({row['wins']} marta yutgan)")
    lines.append("\nSIZ ham shu reytingga tushishingiz mumkin — har kuni kanaldagi postdan omadingizni sinab ko'ring! \U0001F3B0")
    try:
        await context.bot.send_message(CHANNEL_ID, "\n".join(lines), parse_mode=ParseMode.HTML)
    except Exception:
        logger.exception("Haftalik reyting postini kanalga joylashda xatolik")


async def lucky_wheel_spin(update: Update, context: ContextTypes.DEFAULT_TYPE, payload: str) -> None:
    """`/start wheel_<sana>` chuqur-havolasi orqali chaqiriladi. MUHIM:
    Telegram Bot API qoidasi bo'yicha WebApp (Mini App) tugmasi FAQAT
    botning SHAXSIY chatida ishlaydi (kanal postidagi tugmada ishlamaydi) -
    shuning uchun haqiqiy aylanuvchi baraban shu YERDA, shaxsiy chatda
    ochiladi (kanal tugmasi faqat foydalanuvchini shu yerga olib keladi,
    xuddi avvalgidek)."""
    user = update.effective_user
    today = _today_tashkent()
    game_date = payload.split("_", 1)[1] if "_" in payload else ""

    if (get_setting("lucky_wheel_enabled", "1") or "1") != "1":
        await update.message.reply_text(
            "⚠️ Omad g'ildiragi o'yini hozircha o'chirilgan.",
            reply_markup=main_menu_keyboard(user.id),
        )
        return

    if game_date != today:
        await update.message.reply_text(
            "⏰ Bu o'yinning muddati tugagan. Bugungi yangi postni kanalda topib, qayta urinib ko'ring!",
            reply_markup=main_menu_keyboard(user.id),
        )
        return

    if not DASHBOARD_URL or not DASHBOARD_URL.startswith("https://"):
        logger.error("Omad g'ildiragi WebApp uchun DASHBOARD_URL https:// bilan sozlanmagan")
        await update.message.reply_text(
            "⚠️ O'yin vaqtincha ishlamayapti (texnik sozlama). Birozdan so'ng qaytadan urinib ko'ring.",
            reply_markup=main_menu_keyboard(user.id),
        )
        return

    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(
        "\U0001F3B0 G'ildirakni aylantirish", web_app=WebAppInfo(url=f"{DASHBOARD_URL}/omad-gildiragi"),
    )]])
    await update.message.reply_text(
        "\U0001F3B0 <b>Omadingizni sinab ko'ring!</b>\n\n"
        "Pastdagi tugmani bosing — aylanuvchi g'ildirak ochiladi, uni aylantiring va yutuqni bilib oling!",
        parse_mode=ParseMode.HTML, reply_markup=keyboard,
    )
