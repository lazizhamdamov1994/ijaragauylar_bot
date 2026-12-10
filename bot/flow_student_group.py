"""
Talabalar guruhi - botning guruhni TO'LIQ boshqarishi.

MUHIM: guruh "kanal kabi" ishlashi kerak - faqat BOT (va adminlar) yoza
oladi, oddiy a'zolar guruhga yozib (elon yoki boshqa xabar) uni "o'z
uyiga aylantirmasligi" kerak (admin so'zi bilan: "fribgarlar kanalni uy
qilib olmasligi kerak"). Shuning uchun bot biror guruhda ADMIN etilgan
zahoti (my_chat_member yangilanishi) o'zi avtomatik ravishda butun
guruh uchun standart yozish huquqini YOPADI (faqat admin/bot yoza oladi)
va ADMIN_IDS'ga shu guruh ID'sini yuboradi - admin keyin uni admin
panelidagi "student_group_id" sozlamasiga qo'yishi kerak (Task #19).
"""
import logging
from datetime import datetime, timedelta

from telegram import ChatMemberUpdated, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatMemberStatus, ChatType, ParseMode
from telegram.ext import ContextTypes

from common.config import ADMIN_IDS, CHANNEL_ID
from common.db import get_setting, set_setting
from bot.constants import TASHKENT_TZ
from bot.helpers import esc

logger = logging.getLogger(__name__)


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
        await context.bot.set_chat_permissions(chat.id, ChatPermissions(
            can_send_messages=False,
            can_send_audios=False,
            can_send_documents=False,
            can_send_photos=False,
            can_send_videos=False,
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
        logger.exception("Guruh (%s) yozish huquqini cheklashda xatolik", chat.id)
        return

    logger.info("Bot \"%s\" guruhida (%s) admin etildi - yozish huquqi cheklandi.", chat.title, chat.id)
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(
                admin_id,
                f"✅ Bot «{esc(chat.title or '')}» guruhida ADMIN etildi va yozish huquqi "
                f"botdan tashqari HAMMAGA yopildi (faqat bot/adminlar yoza oladi).\n\n"
                f"Agar bu <b>talabalar guruhi</b> bo'lsa, quyidagi ID'ni admin panelidagi "
                f"«student_group_id» sozlamasiga kiriting:\n\n<code>{chat.id}</code>",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            logger.exception("Adminga (%s) guruh ID xabarini yuborib bo'lmadi", admin_id)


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
