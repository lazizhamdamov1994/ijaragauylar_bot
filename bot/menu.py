"""
Asosiy menyu, /start, va "Raqamni tekshirish" (faqat admin uchun)
funksiyalari.
"""
import asyncio
import difflib
import html
import io
import json
import logging
import re
import urllib.parse
from datetime import datetime, timedelta
from datetime import time as dtime

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    KeyboardButton,
    MessageOriginHiddenUser,
    MessageOriginUser,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
    WebAppInfo,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import ContextTypes, ConversationHandler, filters

from common.config import ADMIN_IDS, ADMIN_USERNAME, BOT_TOKEN as TOKEN, CARD_HOLDER, CHANNEL_ID, CHANNEL_USERNAME, DASHBOARD_URL, DB_PATH, DEFAULT_SETTINGS as INITIAL_SETTINGS, MAX_DAILY_LISTINGS, MOD_DAILY_LISTINGS, STALE_CHECK_DAYS

from common.mini_app_auth import create_phone_reveal_token
from common.telegram_media import watermark_telegram_photo

from bot.constants import *  # noqa: F401,F403
from bot.db import *  # noqa: F401,F403
from bot.helpers import *  # noqa: F401,F403
from bot.fraud_detection import *  # noqa: F401,F403
# text_menu_router quyidagi modullardagi show_* funksiyalarni chaqiradi -
# ular menu.py'dan KEYIN emas, shu yerda kerak (birortasi menu.py'ni
# import qilmaydi, shuning uchun aylanma import xavfi yo'q).
from bot.location_alerts import *  # noqa: F401,F403
from bot.admin_panel import *  # noqa: F401,F403
from bot.flow_listing import *  # noqa: F401,F403
from bot.admin_moderators import *  # noqa: F401,F403
from bot.flow_complaint import *  # noqa: F401,F403
from bot.district_alias_ui import *  # noqa: F401,F403

logger = logging.getLogger(__name__)

# ============================= ASOSIY MENYU / START =============================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    payload = context.args[0] if context.args else None

    upsert_user(user.id, user.username, user.full_name)

    if payload and payload.startswith("phone_"):
        await reveal_phone(update, context, payload)
        return

    if payload == "mypage":
        await open_my_page(update, context)
        return

    if payload and payload.startswith("complain_"):
        try:
            listing_id = int(payload.split("_", 1)[1])
            await show_complain_menu(update, context, listing_id)
        except (IndexError, ValueError):
            pass
        return

    # QUYIDAGI 2 TA HOLAT: agar tegishli suhbat (elon_conv/sub_conv)
    # o'z ichki CommandHandler kirish nuqtasi orqali TO'G'RIDAN-TO'G'RI ishlagan
    # bo'lsa (eng ko'p uchraydigan holat), bu yerga umuman yetib kelmaydi. Bu yerga
    # faqat ikki noyob holatda tushadi: (1) foydalanuvchi biror jarayonda "qolib
    # ketgan" bo'lsa, yoki (2) Telegram "qaytgan foydalanuvchida" havola
    # parametrini yo'qotib qo'ygan bo'lsa. Ikkala holatda ham force_reset orqali
    # eski holatni tozalab, ISHONCHLI (bir marta bosish bilan) davom ettiramiz.
    if payload == "elon":
        force_reset_conversation(context, "elon_conv", user.id)
        keyboard = ReplyKeyboardMarkup([[BTN_ELON]], resize_keyboard=True)
        await update.message.reply_text(
            "\U0001F3E0 Uyingizni ijaraga bermoqchimisiz?\n\nPastdagi tugmani bosing \U0001F447",
            reply_markup=keyboard,
        )
        return

    if payload == "buysub":
        force_reset_conversation(context, "sub_conv", user.id)
        keyboard = ReplyKeyboardMarkup([[BTN_SUBSCRIPTION]], resize_keyboard=True)
        await update.message.reply_text(
            "\U0001F513 Limit sotib olmoqchimisiz?\n\nPastdagi tugmani bosing \U0001F447",
            reply_markup=keyboard,
        )
        return

    admin = is_admin(user.id)
    welcome = (
        "Assalomu alaykum! \U0001F44B\n\n"
        "Bu bot orqali:\n"
        "\u2022 Uyingizni <b>maklersiz</b> ijaraga qo'yishingiz mumkin\n"
        "\u2022 Kanaldagi e'lonlardan uy egasi bilan <b>to'g'ridan-to'g'ri</b> bog'lanishingiz mumkin\n\n"
        "Quyidagi menyudan boshlang \U0001F447"
    )

    await update.message.reply_text(welcome, reply_markup=main_menu_keyboard(user.id), parse_mode=ParseMode.HTML)

    btn = channel_link_button()
    if btn:
        await update.message.reply_text(
            "\U0001F3E0 Barcha e'lonlar kanalimizda:",
            reply_markup=InlineKeyboardMarkup([[btn]]),
        )


async def evaluate_phone_reveal(user_id: int, listing_id, username: str = None, full_name: str = None) -> dict:
    """"Uy egasi raqami" uchun YAGONA, Telegram-mustaqil qaror mantig'i -
    HECH QANDAY Telegram xabar yuborilmaydi (faqat tekshiruvlar + baza yon
    ta'sirlari: consume_free_view/consume_bonus_view/log_phone_reveal).
    Shu orqali bot (reveal_phone_core(), pastda) VA web Mini App
    (web/phone_miniapp.py: /webapp/launch-verify) BITTA manbadan - aynan
    bir xil qoidalar bilan - ishlaydi, ikkinchi nusxa yozib mos kelmay
    qolish xavfisiz.

    MUHIM: upsert_user() BU YERDA chaqiriladi (avval start()da chaqirilgani
    uchun reveal_phone_core() o'zi chaqirmasdi) - chunki Direct Link Mini
    App orqali kelgan foydalanuvchi uchun bu ROSTDAN HAM botdagi BIRINCHI
    harakat bo'lishi mumkin (/start hech qachon ishlamagan) - shunsiz
    foydalanuvchi bazada mavjud emasligi sababli bepul ko'rish/ban/limit
    tekshiruvlari noto'g'ri natija berardi.

    Qaytaradi: {"status": "ok"|"banned"|"throttled"|"not_found"|"expired"|
    "moderator_restricted"|"blocked_phone"|"need_limit", ...qo'shimcha
    maydonlar status'ga qarab}."""
    upsert_user(user_id, username, full_name)
    admin = is_admin(user_id)

    if is_banned(user_id):
        return {"status": "banned"}

    # Ommaviy raqam yig'ishni (masalan, boshqa kanalga tarqatish uchun) real
    # vaqtda to'xtatish - admin/moderator bundan mustasno (ular ishi uchun
    # ko'p raqam ko'rishi kerak bo'lishi mumkin).
    if not admin and not is_staff(user_id) and is_auto_throttled(user_id):
        return {"status": "throttled"}

    listing = get_listing(listing_id) if listing_id else None
    if not listing or listing["status"] != "approved":
        return {"status": "not_found"}

    if listing.get("expired"):
        return {"status": "expired"}

    if is_moderator(user_id) and not admin and int(listing["user_id"]) != int(user_id):
        return {"status": "moderator_restricted"}

    blocked = get_blocked_phone(listing["telefon"])
    if blocked:
        return {"status": "blocked_phone"}

    active, expire = is_subscribed(user_id)
    if admin:
        active = True  # Admin uchun har doim cheksiz - obuna holatidan qat'iy nazar.
    # MUHIM: bonus_views - Omad g'ildiragidan yutilgan "1 marta bepul
    # ko'rish" yutuqlari (alohida hisoblanadi - yangi foydalanuvchining
    # standart sinov limitini "yemaydi").
    has_bonus = user_bonus_views(user_id) > 0
    has_free = has_bonus or user_free_used(user_id) < user_free_limit(user_id)

    if not active and not has_free:
        log_paywall_hit(user_id, listing_id)
        return {
            "status": "need_limit",
            "price": subscription_price(),
            "days": subscription_days(),
            "active_subscribers": count_active_subscribers(),
        }

    free_note_kind = None
    free_left = None
    if not active:
        if has_bonus:
            consume_bonus_view(user_id)
            free_note_kind = "bonus"
        else:
            consume_free_view(user_id)
            free_note_kind = "free"
            free_left = max(user_free_limit(user_id) - user_free_used(user_id), 0)

    log_phone_reveal(user_id, listing_id)
    abuse_reason = None
    if not admin and not is_staff(user_id):
        abuse_reason = reveal_abuse_alert_reason(user_id)

    username = listing.get("username") if not is_admin(listing["user_id"]) else None

    return {
        "status": "ok",
        "listing": listing,
        "phone": listing["telefon"],
        "username": username,
        "free_note_kind": free_note_kind,
        "free_left": free_left,
        "abuse_reason": abuse_reason,
    }


async def reveal_phone_core(context: ContextTypes.DEFAULT_TYPE, user_id: int, listing_id) -> None:
    result = await evaluate_phone_reveal(user_id, listing_id)
    status = result["status"]

    if status == "banned":
        await context.bot.send_message(user_id, "\u26a0\ufe0f Sizga botdan foydalanish cheklangan. Savollar bo'lsa, adminga murojaat qiling.")
        return

    if status == "throttled":
        await context.bot.send_message(
            user_id,
            "\u26a0\ufe0f Bugun juda ko'p raqam ko'rdingiz - xavfsizlik maqsadida vaqtincha to'xtatildi. "
            "Ertaga davom etishingiz mumkin. Savol bo'lsa, adminga murojaat qiling.",
        )
        return

    if status == "not_found":
        await context.bot.send_message(user_id, "\u26a0\ufe0f Kechirasiz, bu e'lon topilmadi yoki hali tasdiqlanmagan.", reply_markup=main_menu_keyboard(user_id))
        return

    if status == "expired":
        await context.bot.send_message(user_id, "\u2705 Bu uy allaqachon topshirilgan (ijaraga berilgan).", reply_markup=main_menu_keyboard(user_id))
        return

    if status == "moderator_restricted":
        await context.bot.send_message(
            user_id,
            "\u26a0\ufe0f Kechirasiz, bu e'lon raqamini siz ko'rolmaysiz \u2014 moderator sifatida faqat "
            "o'zingiz joylagan e'lonlar bilan ishlay olasiz.",
            reply_markup=main_menu_keyboard(user_id),
        )
        return

    if status == "blocked_phone":
        await context.bot.send_message(
            user_id,
            "\u26a0\ufe0f <b>Ehtiyot bo'ling!</b>\n\nBu raqam bo'yicha oldin shikoyat qayd etilgan.",
            parse_mode=ParseMode.HTML, reply_markup=main_menu_keyboard(user_id),
        )
        return

    if status == "need_limit":
        price = result["price"]
        days = result["days"]
        per_day = max(price // days, 0)
        active_count = result["active_subscribers"]
        social_proof_line = f"\u2705 {active_count}+ kishi hozir foydalanmoqda\n" if active_count >= 10 else ""
        text = (
            "\U0001F513 <b>Bepul ko'rishlaringiz tugadi</b>\n\n"
            "Yangi uy egalari raqamini ko'rish uchun Limit oling.\n\n"
            f"\U0001F4B3 {days} kun \u2014 <b>{price:,} so'm</b> (kuniga atigi {per_day:,} so'm)\n\n"
            f"\u2705 Kanaldagi BARCHA raqamlarni {days} kun cheklovsiz ko'rasiz\n"
            f"\u2705 Rieltordan bir necha barobar arzon\n"
            f"\u2705 Firibgardan himoyalangan, tekshirilgan e'lonlar\n"
            f"{social_proof_line}"
        )
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(f"\U0001F513 {days} kunlik limit olish", callback_data=f"buy_subscription_{listing_id}")]])
        await context.bot.send_message(user_id, text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        return

    # status == "ok"
    listing = result["listing"]
    free_note = ""
    if result["free_note_kind"] == "bonus":
        free_note = "\n\n<i>\U0001F3B0 Bu \u2014 Omad g'ildiragidan yutgan bepul ko'rishingiz edi.</i>"
    elif result["free_note_kind"] == "free":
        free_note = f"\n\n<i>\U0001F381 Bu \u2014 sizning bepul ko'rishingiz. Yana {result['free_left']} ta bepul ko'rishingiz qoldi.</i>"

    if result["abuse_reason"]:
        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    admin_id,
                    f"\U0001F6A8 <b>Shubhali faollik</b>: user_id {user_id} \u2014 {esc(result['abuse_reason'])}.\n"
                    "\U0001F4CA Batafsil: admin panel \u2192 \u00abXavfli foydalanuvchilar\u00bb.",
                    parse_mode=ParseMode.HTML,
                )
            except Exception:
                logger.exception("Adminga (%s) shubhali faollik xabarini yuborib bo'lmadi", admin_id)

    # MUHIM: kanaldagi "Uy egasi raqami" tugmasi endi (MINI_APP_SHORT_NAME
    # sozlangan bo'lsa) Direct Link Mini App orqali bu yergacha SIRA
    # kelmaydi - to'g'ridan-to'g'ri /webapp/launch'ga tushadi (bot chatini
    # chetlab o'tib). Bu yerga endi FAQAT: (1) eski chuqur-havola
    # (MINI_APP_SHORT_NAME sozlanmagan holatlar uchun zaxira), yoki
    # (2) foydalanuvchi botning o'zida biror joydan shu funksiyani
    # chaqirsa kiradi - ikkala holatda ham 1 qadamlik hop SHART (web_app
    # tugmasi faqat shaxsiy chatda ishlaydi).
    if DASHBOARD_URL and DASHBOARD_URL.startswith("https://"):
        token = create_phone_reveal_token(listing_id, user_id)
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(
            "\U0001F4DE Raqamni ko'rish",
            web_app=WebAppInfo(url=f"{DASHBOARD_URL}/webapp/raqam?token={token}"),
        )]])
        phone = listing["telefon"]
        text = (
            "\U0001F4DE <b>Raqam tayyor!</b>\n\nPastdagi tugmani bosing \U0001F447"
            + free_note
            + f"\n\n<i>(Ilova ochilmasa: <a href=\"tel:{phone}\">{esc(phone)}</a>)</i>"
        )
    else:
        keyboard = None
        text = phone_reveal_text(listing) + free_note

    await context.bot.send_message(
        user_id, text, parse_mode=ParseMode.HTML,
        disable_web_page_preview=True, reply_markup=keyboard,
    )


async def open_my_page(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """"Mening sahifam" - kanal postidagi (yoki botning o'zidagi) tugma
    orqali chaqiriladi. web_app tugmasi FAQAT shaxsiy chatda ishlashi
    mumkinligi uchun (Telegram cheklovi), kanal tugmasi avval shu yerga -
    chuqur-havola orqali botning shaxsiy chatiga - olib keladi, bu yerda esa
    FAQAT bitta aniq Mini App tugmasi bilan javob beradi (reveal_phone_core()
    bilan bir xil naqsh). Mini App ichida /kabinet sahifasi to'liq o'zi -
    mening e'lonlarim (ko'rishlar soni bilan), limit holati, hudud bo'yicha
    xabar, sevimlilar, so'rovlar, qo'llab-quvvatlash - bittasida."""
    if not DASHBOARD_URL or not DASHBOARD_URL.startswith("https://"):
        await update.message.reply_text("⚠️ Hozircha bu funksiya mavjud emas.")
        return
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(
        "\U0001F464 Mening sahifam",
        web_app=WebAppInfo(url=f"{DASHBOARD_URL}/webapp-entry?next=/kabinet"),
    )]])
    await update.message.reply_text(
        "\U0001F464 <b>Mening sahifam</b>\n\nE'lonlaringiz, limit holatingiz, "
        "hudud bo'yicha xabarlaringiz va boshqalar - bittasida.\n\n"
        "Pastdagi tugmani bosing \U0001F447",
        parse_mode=ParseMode.HTML, reply_markup=keyboard,
    )


async def reveal_phone(update: Update, context: ContextTypes.DEFAULT_TYPE, payload: str):
    """/start orqali (masalan eski chuqur-havola) chaqirilganda ishlatiladi."""
    user_id = update.effective_user.id
    try:
        listing_id = int(payload.split("_", 1)[1])
    except (IndexError, ValueError):
        listing_id = None
    await reveal_phone_core(context, user_id, listing_id)


async def channel_phone_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Kanal postidagi \"Uy egasi raqami\" tugmasi - CALLBACK orqali (chuqur-havola
    EMAS), shuning uchun Telegramning \"qaytgan foydalanuvchida ishlamaydi\" degan
    muammosidan butunlay xoli - har doim, har qanday holatda ishlaydi. Muvaffaqiyatli
    bo'lsa, foydalanuvchini AVTOMATIK ravishda botning shaxsiy chatiga o'tkazadi."""
    query = update.callback_query
    listing_id = int(query.data.rsplit("_", 1)[1])
    try:
        await reveal_phone_core(context, query.from_user.id, listing_id)
        await query.answer(url=f"https://t.me/{context.bot.username}")
    except Exception:
        # Foydalanuvchi botni HECH QACHON ishga tushirmagan (Telegram bunga yo'l
        # qo'ymaydi - botlar notanish odamga birinchi bo'lib yoza olmaydi).
        # Bu holatda ham u ISHONCHLI ishlaydi, chunki bu uning ROSTDAN HAM
        # birinchi /start'i bo'ladi - chuqur-havolalar bunday holatda har doim
        # to'g'ri ishlaydi (faqat "qaytgan" foydalanuvchilarda muammo bo'ladi).
        try:
            await query.answer(url=f"https://t.me/{context.bot.username}?start=phone_{listing_id}")
        except Exception:
            logger.exception("Kanal orqali raqam ko'rsatishda xatolik")


async def text_menu_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user_id = update.effective_user.id
    admin = is_admin(user_id)
    staff = is_staff(user_id)

    if text == BTN_LISTINGS:
        listings = get_user_listings(user_id)
        if not listings:
            await update.message.reply_text("Sizda hali e'lonlar yo'q. \u00abE'lon berish\u00bb tugmasini bosing.")
            return
        status_label = {"pending": "\U0001F553 Ko'rib chiqilmoqda", "approved": "\u2705 Tasdiqlangan", "rejected": "\u274c Rad etilgan"}
        lines = []
        active_listings = []
        for lst in listings:
            addr = lst['manzil'] or (lst.get('raw_text') or '')[:40].replace("\n", " ")
            if lst["status"] == "approved" and lst.get("expired"):
                label = "\U0001F534 Topshirilgan (yopilgan)"
            else:
                label = status_label.get(lst['status'], lst['status'])
            line = f"#{lst['id']} \u2014 {esc(addr)} \u2014 {label} ({lst['created_at'][:16]})"
            if lst["status"] == "rejected" and lst.get("reject_reason"):
                line += f"\n   \u21b3 Sabab: {esc(lst['reject_reason'])}"
            lines.append(line)
            if lst["status"] == "approved" and not lst.get("expired"):
                active_listings.append(lst)
        await update.message.reply_text("\U0001F4CB <b>Sizning e'lonlaringiz:</b>\n\n" + "\n".join(lines), parse_mode=ParseMode.HTML)

        if active_listings:
            kb_rows = []
            for lst in active_listings:
                kb_rows.append([InlineKeyboardButton(f"\u2705 #{lst['id']} topshirildi deb belgilash", callback_data=f"selfexpire_{lst['id']}")])
                kb_rows.append([
                    InlineKeyboardButton(f"\u270f\ufe0f #{lst['id']} tahrirlash", callback_data=f"editlisting_{lst['id']}"),
                    InlineKeyboardButton(f"\U0001F5D1 #{lst['id']} o'chirish", callback_data=f"deletelisting_{lst['id']}"),
                ])
            await update.message.reply_text(
                "Uy ijaraga berilgan bo'lsa, shu yerdan belgilab qo'ying \u2014 kanaldan avtomatik olib tashlaymiz. "
                "Narx yoki boshqa ma'lumotni o'zgartirish/o'chirish uchun ham shu yerdan foydalaning:",
                reply_markup=InlineKeyboardMarkup(kb_rows),
            )

    elif text == BTN_LOCATION_ALERT:
        await show_location_alert_screen(update, context)
    elif text == BTN_MY_LOCATIONS:
        await show_my_locations(update, context)
    elif text == BTN_CHANNEL:
        btn = channel_link_button()
        if btn:
            await update.message.reply_text("\U0001F3E0 Barcha e'lonlar kanalimizda:", reply_markup=InlineKeyboardMarkup([[btn]]))
    elif text == BTN_STATS and admin:
        await show_stats(update, context)
    elif text == BTN_STATS and is_moderator(user_id):
        await show_moderator_stats(update, context)
    elif text == BTN_SUBSCRIBERS and admin:
        await show_subscribers(update, context, 0)
    elif text == BTN_SETTINGS and admin:
        await show_settings_menu_or_app(update, context)
    elif text == BTN_PENDING and staff:
        await show_pending(update, context)
    elif text == BTN_BLOCKED and admin:
        await show_blocked(update, context, 0)
    elif text == BTN_MODERATORS and admin:
        await show_moderators(update, context, 0)
    elif text == BTN_FLAGGED and admin:
        await show_flagged(update, context, 0)
    elif text == BTN_LISTINGS_MAP and admin:
        await show_listings_map(update, context)
    elif text == BTN_ADMIN_PANEL and admin:
        await show_admin_panel_link(update, context)
    elif text == BTN_DISTRICT_ALIASES and staff:
        await show_district_alias_districts(update, context)


async def incoming_lead_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """bot/main.py'da ENG OXIRIDA (barcha ConversationHandler va tugma
    handlerlaridan KEYIN) ro'yxatdan o'tkazilgan - shuning uchun faqat
    hech qaysi mavjud oqimga mos kelmagan, oddiy shaxsiy matn xabarlarida
    ishga tushadi. Avval bunday xabar sira ko'rinmasdi (bot sukut saqlardi)
    - endi "Qaynoq mijozlar/Mijozlar bilan ishlash" (admin panel)da
    suhbat sifatida ko'rinishi uchun lead_messages'ga yoziladi, admin(lar)ga
    tezkor bildirishnoma yuboriladi, foydalanuvchiga esa qisqa tasdiq
    qaytariladi (shunsiz "bot javob bermayapti" degan taassurot qolardi)."""
    user = update.effective_user
    text = (update.message.text or "").strip()
    if not text or is_admin(user.id) or is_staff(user.id):
        return
    upsert_user(user.id, user.username, user.full_name)
    log_lead_message(user.id, "in", text)
    await update.message.reply_text("✅ Xabaringiz qabul qilindi. Administrator tez orada javob beradi.")
    uname = f"@{user.username}" if user.username else f"ID:{user.id}"
    alert = (
        f"\U0001F4AC <b>Yangi xabar</b> ({esc(user.full_name or '')} · {esc(uname)})\n\n"
        f"{esc(text)}\n\n"
        "\U0001F4CA Javob berish: admin panel → «Mijozlar bilan ishlash»."
    )
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(admin_id, alert, parse_mode=ParseMode.HTML)
        except Exception:
            pass


async def show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("\U0001F4C5 Kunlik", callback_data="statsperiod_daily"),
         InlineKeyboardButton("\U0001F4C6 Haftalik", callback_data="statsperiod_weekly")],
        [InlineKeyboardButton("\U0001F5D3 Oylik", callback_data="statsperiod_monthly"),
         InlineKeyboardButton("\U0001F4C8 Yillik", callback_data="statsperiod_yearly")],
    ])
    await update.message.reply_text("\U0001F4CA <b>Statistika</b>\n\nQaysi davr bo'yicha ko'rmoqchisiz?", parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def statsperiod_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not is_staff(query.from_user.id):
        await query.answer("Sizda ruxsat yo'q.", show_alert=True)
        return
    period = query.data.rsplit("_", 1)[1]
    text = render_period_stats(period)
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("\U0001F4C5 Kunlik", callback_data="statsperiod_daily"),
         InlineKeyboardButton("\U0001F4C6 Haftalik", callback_data="statsperiod_weekly")],
        [InlineKeyboardButton("\U0001F5D3 Oylik", callback_data="statsperiod_monthly"),
         InlineKeyboardButton("\U0001F4C8 Yillik", callback_data="statsperiod_yearly")],
    ])
    try:
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
    except BadRequest as e:
        if "not modified" not in str(e).lower():
            raise



# ============================= RAQAMNI TEKSHIRISH (faqat admin) =============================

async def check_phone_entry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return ConversationHandler.END
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("\u274c Bekor qilish", callback_data="nav_cancel")]])
    await update.message.reply_text(
        "\U0001F50D Tekshirmoqchi bo'lgan telefon raqamini yozing (+998...):", reply_markup=keyboard
    )
    return CHECK_PHONE_WAIT


async def check_phone_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Bekor qilindi.")
    return ConversationHandler.END


async def check_phone_receive(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await try_escape_to_menu(update, context):
        return ConversationHandler.END
    raw = (update.message.text or "").strip()
    phone = normalize_phone(raw)
    if not phone:
        await update.message.reply_text("\u26a0\ufe0f Raqam formati noto'g'ri. Masalan: +998901234567. Qaytadan yozing:")
        return CHECK_PHONE_WAIT

    blocked = get_blocked_phone(phone)
    admin = is_admin(update.effective_user.id)
    log_phone_check_use(update.effective_user.id)
    if blocked:
        await update.message.reply_text(
            f"\u26a0\ufe0f <b>Ehtiyot bo'ling!</b>\n\n"
            f"<code>{esc(phone)}</code> raqami bo'yicha oldin shikoyat qayd etilgan.\n"
            f"Iltimos, bu raqam bilan bog'liq shaxsga ehtiyotkorlik bilan yondashing.",
            parse_mode=ParseMode.HTML, reply_markup=main_menu_keyboard(update.effective_user.id),
        )
    else:
        await update.message.reply_text(
            f"\u2705 <code>{esc(phone)}</code> raqami bo'yicha hech qanday shikoyat qayd etilmagan.",
            parse_mode=ParseMode.HTML, reply_markup=main_menu_keyboard(update.effective_user.id),
        )
    return ConversationHandler.END


