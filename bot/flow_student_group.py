"""
Talabalar guruhi - botning guruhni TO'LIQ boshqarishi.

MUHIM (YANGI MODEL): guruhga yozish huquqi Telegram darajasida QOTIB
QOLGAN cheklov EMAS - standart ruxsat OCHIQ (matn/rasm/video), lekin
HAR BIR xabarni bot nazorat qiladi:
  - Faol Limit (oylik obuna)i YO'Q odam yozsa - xabari DARHOL o'chiriladi
    va o'rniga "Limit sotib oling" tugmali, 1 daqiqadan keyin o'zi
    o'chib ketadigan ogohlantirish chiqadi.
  - Faol Limiti BOR odam yozsa - xabari qoladi, ketma-ket (rasmlar +
    keyin matn) yozgan xabarlari BITTA "e'lon joylash" sifatida
    birlashtiriladi (SESSION_WINDOW_SECONDS ichida) va sessiya
    yakunlanganda avtomatik "listings" bazasiga yoziladi - saytda
    ko'rinishi, tahrirlash/shikoyat tizimi ishlashi uchun. 15 daqiqalik
    kutish (student_group_post_cooldown_minutes) har bir XABARGA emas,
    har bir YANGI SESSIYAGA (ya'ni haqiqiy yangi e'lon urinishiga)
    nisbatan tekshiriladi - shu sababli rasm+matn ketma-ket yuborish
    hech qachon o'z-o'zini bloklab qo'ymaydi.

Bot biror guruhda ADMIN etilgan zahoti (my_chat_member yangilanishi)
yuqoridagi "ochiq, lekin nazorat ostida" ruxsatlarni o'rnatadi va
ADMIN_IDS'ga shu guruh ID'sini yuboradi - admin keyin uni admin
panelidagi "student_group_id" sozlamasiga qo'yishi kerak (Task #19).
"""
import logging
import time
from datetime import datetime, timedelta

from telegram import ChatMemberUpdated, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatMemberStatus, ChatType, ParseMode
from telegram.ext import ContextTypes

from common.ai import ai_extract_listing_fields
from common.config import ADMIN_IDS, CHANNEL_ID
from common.db import get_setting, is_subscribed, set_setting
from common.districts import detect_district, detect_phone, detect_price
from bot.constants import TASHKENT_TZ
from bot.db import minutes_since_last_listing, save_quick_listing, update_listing_status
from bot.helpers import esc, is_staff

logger = logging.getLogger(__name__)

# MUHIM: bitta odamning ketma-ket (masalan 5 ta rasm, so'ng matn) xabarlari
# shuncha soniya ICHIDA kelsa - BITTA e'lon urinishi hisoblanadi (15
# daqiqalik kutish faqat SHU "to'plam"lar orasida tekshiriladi, har bir
# alohida xabarga emas). Modul darajasidagi oddiy dict - botni qayta
# ishga tushirish sessiyani yo'qotadi, lekin bu muammo emas (qisqa
# muddatli, tugallanmagan loyihani qayta boshlash kifoya).
SESSION_WINDOW_SECONDS = 90
NUDGE_AUTODELETE_SECONDS = 60
_group_sessions: dict = {}


async def on_bot_chat_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """`my_chat_member` - botning o'zi biror guruh/kanalda qanday a'zo
    bo'lishi o'zgarganda keladi. Bizni faqat BIR holat qiziqtiradi: bot
    guruhda ENDI ADMIN bo'lgan (avval admin bo'lmagan) - shunda darhol
    guruhni "faqat bot/admin yoza oladi" rejimiga o'tkazamiz."""
    cm: ChatMemberUpdated = update.my_chat_member
    chat = cm.chat
    if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return

    was_admin = cm.old_chat_member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    is_admin_now = cm.new_chat_member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    if was_admin or not is_admin_now:
        return

    try:
        # MUHIM: matn/rasm/video YOZISH OCHIQ qoldiriladi - chunki Limiti
        # bor odamlar to'g'ridan-to'g'ri shu yerga elon joylashi kerak
        # (bot ularning xabarini o'chirmaydi). Nazorat Telegram ruxsati
        # darajasida EMAS, har bir xabarni ko'rib chiquvchi bot handler'i
        # (on_student_group_message) darajasida amalga oshadi - Limiti
        # yo'qlarning xabari O'SHA YERDA o'chiriladi.
        await context.bot.set_chat_permissions(chat.id, ChatPermissions(
            can_send_messages=True,
            can_send_audios=False,
            can_send_documents=False,
            can_send_photos=True,
            can_send_videos=True,
            can_send_video_notes=False,
            can_send_voice_notes=False,
            can_send_polls=False,
            can_send_other_messages=False,
            can_add_web_page_previews=False,
            can_change_info=False,
            can_invite_users=False,
            can_pin_messages=False,
            can_manage_topics=False,
        ))
    except Exception:
        logger.exception("Guruh (%s) ruxsatlarini o'rnatishda xatolik", chat.id)
        return

    logger.info("Bot \"%s\" guruhida (%s) admin etildi - nazorat ostida yozish rejimi o'rnatildi.", chat.title, chat.id)
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(
                admin_id,
                f"✅ Bot «{esc(chat.title or '')}» guruhida ADMIN etildi.\n\n"
                f"Yozish huquqi ochiq qoldirildi, lekin bot har bir xabarni nazorat qiladi: "
                f"faol Limiti yo'q odamning xabari avtomatik o'chiriladi.\n\n"
                f"Agar bu <b>talabalar guruhi</b> bo'lsa, quyidagi ID'ni admin panelidagi "
                f"«student_group_id» sozlamasiga kiriting:\n\n<code>{chat.id}</code>",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            logger.exception("Adminga (%s) guruh ID xabarini yuborib bo'lmadi", admin_id)


async def _delete_message_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data
    try:
        await context.bot.delete_message(data["chat_id"], data["message_id"])
    except Exception:
        pass


async def _send_ephemeral_notice(context: ContextTypes.DEFAULT_TYPE, chat_id: int, text: str, keyboard=None) -> None:
    """Qisqa muddatli ogohlantirish - NUDGE_AUTODELETE_SECONDS o'tgach
    o'zi o'chib ketadi, guruh "iflos" bo'lib qolmasligi uchun."""
    try:
        notice = await context.bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
    except Exception:
        logger.exception("Guruhga ogohlantirish yuborib bo'lmadi: %s", chat_id)
        return
    if context.job_queue:
        context.job_queue.run_once(
            _delete_message_job, NUDGE_AUTODELETE_SECONDS,
            data={"chat_id": chat_id, "message_id": notice.message_id},
        )


async def _finalize_group_session(context: ContextTypes.DEFAULT_TYPE) -> None:
    """SESSION_WINDOW_SECONDS ichida yangi xabar kelmadi - demak foydalanuvchi
    elonini yozib bo'ldi. Yig'ilgan matn/rasmlarni BITTA e'lon sifatida
    "listings" bazasiga yozamiz (saytda ko'rinishi, tahrirlash/shikoyat
    tizimi ishlashi uchun) - guruhdagi xabarning o'zi daxlsiz qoladi,
    faqat kuzatuv yozuvi qo'shiladi."""
    job = context.job
    key = (job.data["chat_id"], job.data["user_id"])
    session = _group_sessions.pop(key, None)
    if not session:
        return

    raw_text = "\n".join(t for t in session["texts"] if t).strip()
    extracted = {}
    if raw_text:
        try:
            extracted = ai_extract_listing_fields(raw_text) or {}
        except Exception:
            logger.exception("Guruh elonidan AI orqali maydon ajratishda xatolik")
    manzil = extracted.get("manzil") or detect_district(raw_text) or "Aniqlanmagan"
    narx = extracted.get("narx") or detect_price(raw_text) or "Kelishiladi"
    xona = extracted.get("xona") or ""
    telefon = detect_phone(raw_text) or ""

    try:
        listing_id = save_quick_listing(
            session["user_id"], session["username"], session["full_name"],
            telefon, manzil, narx, raw_text, session["photos"], xona=xona,
        )
        update_listing_status(listing_id, "approved", channel_msg_id=session["first_message_id"])
        logger.info("Talabalar guruhiga to'g'ridan-to'g'ri joylangan elon bazaga yozildi: listing_id=%s", listing_id)
    except Exception:
        logger.exception("Guruhga to'g'ridan-to'g'ri joylangan elonni bazaga yozishda xatolik")


async def on_student_group_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Talabalar guruhidagi HAR BIR xabarni ko'rib chiqadi (guruh ruxsati
    ataylab ochiq qoldirilgan - shuning uchun bu yerdagi nazorat
    MUHIM): faol Limiti yo'q odamning xabari o'chiriladi, bor odamniki
    esa sessiya sifatida yig'ilib, yakunida elon sifatida bazaga
    yoziladi (_finalize_group_session)."""
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if not message or not chat or not user or user.is_bot:
        return

    student_group_id = get_setting("student_group_id", "")
    if not student_group_id or str(chat.id) != str(student_group_id):
        return
    if is_staff(user.id):
        return  # adminlar/moderatorlar guruhda erkin, nazoratsiz yozadi

    subscribed, _ = is_subscribed(user.id)
    if not subscribed:
        try:
            await context.bot.delete_message(chat.id, message.message_id)
        except Exception:
            logger.exception("Limiti yo'q foydalanuvchi xabarini o'chirib bo'lmadi: %s", user.id)
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(
            "\U0001F513 Limit sotib olish", url=f"https://t.me/{context.bot.username}?start=buysub",
        )]])
        await _send_ephemeral_notice(
            context, chat.id,
            "\U0001F512 Bu guruhga yozish uchun faol <b>Limit</b> (oylik obuna) kerak.\n\n"
            "Pastdagi tugma orqali sotib oling \U0001F447",
            keyboard,
        )
        return

    key = (chat.id, user.id)
    session = _group_sessions.get(key)
    if session is None:
        cooldown = int(get_setting("student_group_post_cooldown_minutes", "15") or "15")
        minutes_ago = minutes_since_last_listing(user.id)
        if minutes_ago is not None and minutes_ago < cooldown:
            wait_min = max(1, round(cooldown - minutes_ago))
            try:
                await context.bot.delete_message(chat.id, message.message_id)
            except Exception:
                logger.exception("Tez-tez yozgan foydalanuvchi xabarini o'chirib bo'lmadi: %s", user.id)
            await _send_ephemeral_notice(
                context, chat.id,
                f"⏳ Ketma-ket juda tez-tez e'lon joylay olmaysiz (firibgarlikdan himoya).\n\n"
                f"Yana <b>{wait_min} daqiqa</b>dan so'ng qaytadan urinib ko'ring.",
            )
            return
        session = {
            "texts": [], "photos": [], "first_message_id": message.message_id,
            "user_id": user.id, "full_name": user.full_name, "username": user.username,
        }
        _group_sessions[key] = session
    else:
        old_job = session.pop("job", None)
        if old_job:
            old_job.schedule_removal()

    text = message.text or message.caption or ""
    if text:
        session["texts"].append(text)
    if message.photo:
        session["photos"].append(message.photo[-1].file_id)

    if context.job_queue:
        session["job"] = context.job_queue.run_once(
            _finalize_group_session, SESSION_WINDOW_SECONDS,
            data={"chat_id": chat.id, "user_id": user.id},
        )


async def job_promote_student_group(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Asosiy kanalda talabalar guruhini tanishtiruvchi reklama posti -
    admin belgilagan oraliqda (sozlamalar: student_group_promo_interval_hours,
    standart 2 soat). job_promote_limit (bot/flow_complaint.py) bilan BIR
    XIL naqsh: JobQueue tez-tez (har 30 daqiqada) tekshiradi, lekin oxirgi
    joylashdan buyon yetarli vaqt o'tmagan bo'lsa chiqib ketadi - shu
    tariqa admin oraliqni o'zgartirsa, botni qayta ishga tushirmasdan,
    keyingi tekshiruvda kuchga kiradi."""
    if not CHANNEL_ID:
        return
    invite_link = get_setting("student_group_invite_link", "")
    if not invite_link:
        return

    interval_hours = max(1, int(get_setting("student_group_promo_interval_hours", "2") or "2"))
    last_run = get_setting("_last_student_group_promo_run_at", "")
    if last_run:
        try:
            if datetime.now(TASHKENT_TZ) - datetime.fromisoformat(last_run) < timedelta(hours=interval_hours):
                return
        except ValueError:
            pass

    text = (
        "\U0001F393 <b>Talabalar uchun maxsus guruh!</b>\n\n"
        "Uy qidirayotgan talabalar uchun alohida guruh ochdik — u yerda "
        "e'lonlar uy egasining telefon raqami bilan OCHIQ holda joylanadi, "
        "hech qanday qo'shimcha to'siq yo'q.\n\n"
        "✅ Faqat talabalar uchun mos uylar\n"
        "✅ Raqamlar yashirilmaydi\n"
        "✅ Maklerlardan himoyalangan\n\n"
        "Qo'shiling \U0001F447"
    )
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("\U0001F393 Talabalar guruhiga qo'shilish", url=invite_link)]])
    try:
        await context.bot.send_message(CHANNEL_ID, text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        set_setting("_last_student_group_promo_run_at", datetime.now(TASHKENT_TZ).isoformat())
    except Exception:
        logger.exception("Talabalar guruhi reklamasini kanalga yuborishda xatolik")
