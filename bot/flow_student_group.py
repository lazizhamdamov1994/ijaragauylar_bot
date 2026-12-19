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
from telegram.ext import ContextTypes, ConversationHandler

from common.ai import ai_extract_listing_fields
from common.config import ADMIN_IDS, CHANNEL_ID
from common.db import get_setting, set_setting
from common.districts import detect_district, detect_phone, detect_price
from bot.constants import GROUP_SUB_WAIT_RECEIPT, TASHKENT_TZ
from bot.db import (
    approve_group_post_request,
    count_vouches_for_listing,
    delete_listing_row,
    get_group_post_request,
    get_listing,
    has_user_vouched,
    is_group_post_subscribed,
    is_group_trusted_poster,
    mark_group_trusted_poster,
    minutes_since_last_listing,
    reject_group_post_request,
    save_group_post_request,
    save_quick_listing,
    save_vouch,
    update_group_draft_listing,
    update_listing_status,
    upsert_user,
)
from bot.helpers import card_html, card_payment_keyboard, esc, is_staff, main_menu_keyboard

logger = logging.getLogger(__name__)

# MUHIM: bitta odamning ketma-ket (masalan avval rasmlar, BIR OZDAN
# KEYIN alohida matn) xabarlari shuncha soniya ICHIDA kelsa - BITTA
# e'lon urinishi hisoblanadi (15 daqiqalik kutish faqat SHU "to'plam"lar
# orasida tekshiriladi). Shikoyat tugmasi bu oynani ENDI kutmaydi
# (birinchi xabarning o'zida DARHOL chiqadi) - shuning uchun bu oynani
# real foydalanuvchilar xatti-harakatiga (rasm yuklab, bir oz o'ylab,
# keyin matn yozish) yetarlicha keng qoldirish xavfsiz: tor qilish
# ENDI tezlikka yordam bermaydi, faqat "matn hali kelmadi" deb bekor
# qilib yuborish xavfini oshiradi. Modul darajasidagi oddiy dict - botni
# qayta ishga tushirish sessiyani yo'qotadi, lekin bu muammo emas.
SESSION_WINDOW_SECONDS = 90
NUDGE_AUTODELETE_SECONDS = 10
_group_sessions: dict = {}

# MUHIM: bu guruh - FAQAT uy egalarining o'zi to'g'ridan-to'g'ri
# joylaydigan, maklersiz tizim. "Makler haqi bor" kabi xizmat/to'lov
# taklif qiluvchi e'lonlar bu yerda MUTLAQO qabul qilinmaydi (admin
# so'zi bilan: "makler haqqi bor yoki makler haqi bor usluga bor degan
# sozlar bolsa ham elonni qabul qilmaysan"). MUHIM: faqat "makler"
# so'zining o'zi EMAS - aks holda "maklerSIZ" degan YAXSHI so'z ham
# noto'g'ri ushlanib qolardi.
_BROKER_FEE_KEYWORDS = ("makler haqi", "makler haqqi", "makler xizmati")

# MUHIM: "uy kerak"/"kvartira kerak" kabi iboralar - bu ODDIY SO'ROV
# (kimdir uy QIDIRMOQDA), E'LON EMAS (hech kim hali uyini ijaraga
# TAKLIF qilmayapti) - shuning uchun bunday xabarlarga elon/shikoyat
# tugmasi BUTUNLAY biriktirilmaydi (xabarning o'zi esa daxlsiz qoladi -
# bu qoida buzilishi emas, oddiy suhbat).
_SEEKER_KEYWORDS = (
    "uy kerak", "kvartira kerak", "xona kerak", "ijara kerak",
    "qidiryapman", "qidirmoqdaman", "izlayapman", "topib bering", "topib bera olasiz",
    "joy bormi", "joy bo'shmi", "o'rin bormi",
    # MUHIM: ko'p odam kirill harflarida va ruscha yozadi - lotin
    # iboralarining o'zi YETARLI EMAS (haqiqiy misol: "студиа кере" -
    # "kerak"ning so'zlashuv/kirill shakli - oldin ushlanmagan edi).
    "кере", "керак", "нужна квартира", "нужен дом", "ищу квартиру", "ищу жилье", "сниму квартиру",
)


def _looks_like_seeker_message(text: str) -> bool:
    low = (text or "").lower()
    return any(kw in low for kw in _SEEKER_KEYWORDS)


def _mentions_broker_fee(text: str) -> bool:
    """MUHIM: so'z birikmasi topilgan joydan DARHOL keyingi bo'lakda
    "yo'q"/"emas" kabi inkor so'zi bo'lsa - rad ETILMAYDI (masalan
    "makler haqi YO'Q" aslida YAXSHI e'lon, uni ham xuddi "makler haqi
    BOR" kabi bloklab qo'yish katta xato bo'lardi)."""
    low = text.lower()
    for kw in _BROKER_FEE_KEYWORDS:
        idx = low.find(kw)
        if idx == -1:
            continue
        window = low[idx + len(kw): idx + len(kw) + 20]
        if "yo'q" in window or "yoq" in window or "emas" in window:
            continue
        return True
    return False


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


def _extract_fields(raw_text: str) -> dict:
    """Tezkor (AI'siz, regex asosidagi) maydon aniqlash - har bir xabar
    kelganda DARHOL draft'ni yangilash uchun ishlatiladi (AI chaqiruvi
    sekin, har xabarda emas, faqat sessiya YAKUNLANGANDA bir marta
    ishlatiladi, pastdagi _finalize_group_session'da)."""
    return {
        "manzil": detect_district(raw_text) or "Aniqlanmagan",
        "narx": detect_price(raw_text) or "Kelishiladi",
        "telefon": detect_phone(raw_text) or "",
    }


async def _reject_group_session(context: ContextTypes.DEFAULT_TYPE, chat_id: int, session: dict, reason_text: str) -> None:
    """Sessiya qoidalarga mos emasligi sababli rad etilganda (matn yo'q
    yoki makler haqi so'zlari bor) - sessiyadagi BARCHA xabarlar (va
    ularga DARHOL biriktirilgan shikoyat-tugmali xabar ham) o'chiriladi,
    draft sifatida yaratilgan e'lon bazadan ham butunlay o'chiriladi
    (aks holda saytda "yarim elon" osilib qolardi), va foydalanuvchiga
    sabab tushuntirilgan qisqa muddatli ogohlantirish yuboriladi. MUHIM:
    bu holatda "listings" bazasida HECH NARSA qolmaydi - shuning uchun
    15 daqiqalik kutishni ham ISTE'MOL qilmaydi, foydalanuvchi darhol
    to'g'rilab qayta urinib ko'rishi mumkin."""
    if session.get("listing_id"):
        try:
            delete_listing_row(session["listing_id"])
        except Exception:
            logger.exception("Rad etilgan draft e'lonni (%s) bazadan o'chirib bo'lmadi", session["listing_id"])
    for mid in session.get("message_ids", []) + ([session["button_message_id"]] if session.get("button_message_id") else []):
        try:
            await context.bot.delete_message(chat_id, mid)
        except Exception:
            logger.exception("Rad etilgan sessiya xabarini (%s) o'chirib bo'lmadi", mid)
    mention = f'<a href="tg://user?id={session["user_id"]}">{esc(session["full_name"])}</a>'
    await _send_ephemeral_notice(context, chat_id, f"{mention}, {reason_text}")


async def _withdraw_as_non_listing(context: ContextTypes.DEFAULT_TYPE, chat_id: int, session: dict) -> None:
    """Bu HECH QANDAY qoida buzilishi EMAS - sessiya aslida "uy kerak"
    kabi oddiy SO'ROV ekani aniqlandi, e'lon emas. Foydalanuvchining
    xabari daxlsiz qoladi (o'chirilmaydi, ogohlantirish ham yo'q) -
    faqat bot o'zi DARHOL yaratgan draft e'lon va shikoyat-tugmali
    xabar jimgina bekor qilinadi (chunki shikoyat qiladigan e'lonning
    o'zi yo'q)."""
    if session.get("listing_id"):
        try:
            delete_listing_row(session["listing_id"])
        except Exception:
            logger.exception("So'rov xabari uchun yaratilgan draft e'lonni (%s) o'chirib bo'lmadi", session["listing_id"])
    if session.get("button_message_id"):
        try:
            await context.bot.delete_message(chat_id, session["button_message_id"])
        except Exception:
            logger.exception("So'rov xabari tagidagi shikoyat tugmasini (%s) o'chirib bo'lmadi", session["button_message_id"])


async def _finalize_group_session(context: ContextTypes.DEFAULT_TYPE) -> None:
    """SESSION_WINDOW_SECONDS ichida yangi xabar kelmadi - demak foydalanuvchi
    elonini yozib bo'ldi. E'lon (va shikoyat tugmasi) ALLAQACHON birinchi
    xabarning o'zidayoq (on_student_group_message'da) DARHOL yaratilgan -
    bu yerda faqat YAKUNIY tekshiruv (matn bormi, makler-haqi so'zlari
    yo'qmi) va AI orqali aniqroq manzil/narx bilan so'nggi yangilanish
    bajariladi."""
    job = context.job
    chat_id = job.data["chat_id"]
    key = (chat_id, job.data["user_id"])
    session = _group_sessions.pop(key, None)
    logger.info("Talabalar guruhi sessiyasi yakunlanmoqda: chat_id=%s user_id=%s topildimi=%s", chat_id, job.data["user_id"], bool(session))
    if not session:
        return

    raw_text = "\n".join(t for t in session["texts"] if t).strip()

    # MUHIM: "uy kerak" kabi so'rov xabarlari - e'lon EMAS, shuning
    # uchun shikoyat tugmasi kerak emas. Agar bu allaqachon birinchi
    # xabarning o'zidayoq aniqlangan bo'lsa (listing_id yo'q) - bu yerda
    # qilinadigan hech narsa qolmagan. Aks holda (masalan birinchi
    # xabar rasm edi, so'rov matni keyinroq kelgan bo'lsa) - hozir
    # aniqlab, draft'ni jimgina bekor qilamiz.
    if session.get("listing_id") is None:
        return
    if _looks_like_seeker_message(raw_text):
        await _withdraw_as_non_listing(context, chat_id, session)
        return

    # MUHIM: faqat rasm, HECH QANDAY matnsiz yuborilgan "elon" qabul
    # qilinmaydi (admin so'zi bilan: "alohida rasmni o'zini yuborsam
    # qabul qilmaysan - elonni rasm va matn qoshilib kelishi kerak").
    if not raw_text:
        await _reject_group_session(
            context, chat_id, session,
            "e'lon qabul qilinmadi — faqat rasm yetarli emas, rasmlar bilan birga "
            "<b>albatta matn</b> (manzil, narx va h.k.) ham yuborilishi kerak.",
        )
        return

    # MUHIM: bu guruh maklersiz tizim - "makler haqi/haqqi/xizmati" kabi
    # xizmat/to'lov taklif qiluvchi e'lonlar mutlaqo qabul qilinmaydi.
    if _mentions_broker_fee(raw_text):
        await _reject_group_session(
            context, chat_id, session,
            "e'lon qabul qilinmadi — bu guruh FAQAT uy egalari uchun, maklerlik xizmati/haqi "
            "bilan bog'liq e'lonlar bu yerda joylanmaydi.",
        )
        return

    fields = _extract_fields(raw_text)
    try:
        extracted = ai_extract_listing_fields(raw_text) or {}
    except Exception:
        logger.exception("Guruh elonidan AI orqali maydon ajratishda xatolik")
        extracted = {}
    manzil = extracted.get("manzil") or fields["manzil"]
    narx = extracted.get("narx") or fields["narx"]
    xona = extracted.get("xona") or ""
    telefon = fields["telefon"]

    # MUHIM: manzil (tuman/hudud) HECH QANDAY usulda (AI ham, regex ham)
    # aniqlanmasa - bu "Aniqlanmagan" degan foydasiz yozuv bilan saytga
    # chiqib ketmasligi kerak (haqiqiy xato: kirill/g'alati matnli
    # xabar shu holda saytda paydo bo'lgan edi). Manzilsiz "elon"
    # odatda yo aralash/noaniq matn, yo seeker-filtr ushlamagan so'rov.
    if manzil == "Aniqlanmagan":
        await _reject_group_session(
            context, chat_id, session,
            "e'lon qabul qilinmadi — manzil (tuman/hudud nomi) aniq ko'rsatilmagan. "
            "Iltimos, qaysi tuman/hududda ekanini aniq yozib, qaytadan yuboring.",
        )
        return

    try:
        update_group_draft_listing(session["listing_id"], manzil, narx, xona, telefon, raw_text, session["photos"])
        logger.info("Talabalar guruhiga to'g'ridan-to'g'ri joylangan elon yakunlandi: listing_id=%s", session["listing_id"])
    except Exception:
        logger.exception("Guruh draft e'lonini (%s) yakuniy yangilashda xatolik", session["listing_id"])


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

    # MUHIM: bu yerda umumiy Limit (is_subscribed) EMAS, maxsus
    # "guruhga yozish huquqi" (is_group_post_subscribed) tekshiriladi -
    # ikkisi butunlay ALOHIDA, mustaqil mahsul (narxi ham ancha arzon).
    # "student_group_paid_required" O'CHIQ bo'lsa (admin vaqtincha
    # bepul qilib qo'ygan) - bu tekshiruv UMUMAN o'tkazilmaydi, HAMMA
    # (obunasi bo'lmasa ham) yoza oladi - matn/makler-haqi tekshiruvi
    # va 15 daqiqalik kutish esa baribir ishlab turaveradi.
    paid_required = get_setting("student_group_paid_required", "1") == "1"
    subscribed, _ = is_group_post_subscribed(user.id)
    if paid_required and not subscribed:
        try:
            await context.bot.delete_message(chat.id, message.message_id)
        except Exception:
            logger.exception("Huquqi yo'q foydalanuvchi xabarini o'chirib bo'lmadi: %s", user.id)
        price = int(get_setting("student_group_subscription_price", "10000") or "10000")
        mention = f'<a href="tg://user?id={user.id}">{esc(user.full_name)}</a>'
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(
            "\U0001F393 Limit sotib olish", url=f"https://t.me/{context.bot.username}?start=groupsub",
        )]])
        await _send_ephemeral_notice(
            context, chat.id,
            f"\U0001F512 {mention}, bu guruhga yozish uchun faol <b>obuna yo'q</b>.\n\n"
            f"Oylik obuna narxi — <b>{price:,} so'm</b>. Pastdagi tugma orqali sotib oling \U0001F447",
            keyboard,
        )
        return

    key = (chat.id, user.id)
    session = _group_sessions.get(key)
    text = message.text or message.caption or ""
    photo_id = message.photo[-1].file_id if message.photo else None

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

        photos_so_far = [photo_id] if photo_id else []

        # MUHIM: "uy kerak"/"kvartira kerak" kabi SO'ROV xabarlari e'lon
        # emas - ularga elon/shikoyat tugmasi umuman yaratilmaydi (xabar
        # o'zi daxlsiz, erkin suhbat sifatida qoladi).
        if _looks_like_seeker_message(text):
            session = {
                "texts": [text] if text else [], "photos": photos_so_far, "message_ids": [message.message_id],
                "first_message_id": message.message_id, "user_id": user.id, "full_name": user.full_name,
                "username": user.username, "listing_id": None, "button_message_id": None,
            }
            _group_sessions[key] = session
        else:
            # MUHIM: e'lon (va shikoyat tugmasi) BIRINCHI xabarning
            # o'zidayoq DARHOL yaratiladi - yakuniy tekshiruv (matn
            # bormi, makler-haqi so'zlari yo'qmi, so'rov emasmi) faqat
            # sessiya tugagach (_finalize_group_session) bajariladi;
            # mos kelmasa, bu draft o'sha yerda butunlay bekor qilinadi.
            fields = _extract_fields(text)
            try:
                listing_id = save_quick_listing(
                    user.id, user.username, user.full_name,
                    fields["telefon"], fields["manzil"], fields["narx"], text, photos_so_far,
                    source="student_group",
                )
                update_listing_status(listing_id, "approved", channel_msg_id=message.message_id)
            except Exception:
                logger.exception("Guruh uchun draft e'lon yaratib bo'lmadi: user_id=%s", user.id)
                return

            button_message_id = None
            try:
                keyboard = InlineKeyboardMarkup([[
                    InlineKeyboardButton("✅ Ishonchli", callback_data=f"groupvouch_{listing_id}"),
                    InlineKeyboardButton("⚠️ Etiroz", callback_data=f"chcomplain_{listing_id}"),
                ]])
                sent = await context.bot.send_message(
                    chat.id, "Ushbu e'lon haqida fikringiz bo'lsa, pastdagi tugmalardan foydalaning \U0001F447",
                    reply_to_message_id=message.message_id, reply_markup=keyboard,
                )
                button_message_id = sent.message_id
            except Exception:
                logger.exception("Guruh elonining tagiga tugmalarni DARHOL qo'yib bo'lmadi: listing_id=%s", listing_id)

            session = {
                "texts": [text] if text else [], "photos": photos_so_far, "message_ids": [message.message_id],
                "first_message_id": message.message_id, "user_id": user.id, "full_name": user.full_name,
                "username": user.username, "listing_id": listing_id, "button_message_id": button_message_id,
            }
            _group_sessions[key] = session
    else:
        old_job = session.pop("job", None)
        if old_job:
            old_job.schedule_removal()
        if text:
            session["texts"].append(text)
        if photo_id:
            session["photos"].append(photo_id)
        session["message_ids"].append(message.message_id)

        # Draftni DARHOL (tezkor, AI'siz) yangilab boramiz - shunda
        # shikoyat tugmasi tagidagi elon ham jonli ravishda to'lib boradi.
        # MUHIM: "uy kerak" kabi so'rov sifatida klassifikatsiya
        # qilingan sessiyada listing_id yo'q - yangilash shart emas.
        if session.get("listing_id"):
            raw_text_so_far = "\n".join(t for t in session["texts"] if t).strip()
            fields = _extract_fields(raw_text_so_far)
            try:
                update_group_draft_listing(
                    session["listing_id"], fields["manzil"], fields["narx"], "", fields["telefon"],
                    raw_text_so_far, session["photos"],
                )
            except Exception:
                logger.exception("Guruh draft e'lonini (%s) jonli yangilashda xatolik", session["listing_id"])

    if context.job_queue:
        session["job"] = context.job_queue.run_once(
            _finalize_group_session, SESSION_WINDOW_SECONDS,
            data={"chat_id": chat.id, "user_id": user.id},
        )
        logger.info("Guruh sessiyasi yangilandi, %s soniyadan keyin yakunlanadi: chat_id=%s user_id=%s", SESSION_WINDOW_SECONDS, chat.id, user.id)
    else:
        logger.warning("JobQueue mavjud emas - guruh elonini yakunlab bo'lmaydi (user_id=%s)! python-telegram-bot[job-queue] o'rnatilganini tekshiring.", user.id)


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


# ============================= GURUHGA YOZISH HUQUQI (ALOHIDA, ARZON OBUNA) =============================
# MUHIM: bu umumiy "Limit" (kanal uchun, qimmat) bilan HECH QANDAY aloqasi
# yo'q mustaqil mahsulot - guruhga TO'G'RIDAN-TO'G'RI yozish huquqining
# o'zi uchun, ancha arzon (student_group_subscription_price, standart
# 10 000 so'm/oy). Chek admin tomonidan qo'lda tasdiqlanadi (AI avtomatik
# tasdiqlash YO'Q - admin so'zi bilan "bot admin tasdiqlasa keyin guruhga
# yozish limiti ochiladi").

async def group_sub_entry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    upsert_user(user.id, user.username, user.full_name)
    target = update.message
    active, expire = is_group_post_subscribed(user.id)
    if active:
        await target.reply_text(
            f"✅ Sizda allaqachon faol guruhga yozish huquqi bor.\nMuddati: <b>{expire[:10]}</b> gacha.",
            parse_mode=ParseMode.HTML,
        )
        return ConversationHandler.END

    price = int(get_setting("student_group_subscription_price", "10000") or "10000")
    text = card_html(price, purpose="Talabalar guruhiga yozish huquqi (1 oy)")
    keyboard = card_payment_keyboard()
    await target.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
    return GROUP_SUB_WAIT_RECEIPT


async def group_sub_cancel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("❌ Bekor qilindi.")
    return ConversationHandler.END


async def group_sub_receipt(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        await update.message.reply_text("⚠️ Iltimos, to'lov chekining skrinshotini RASM sifatida yuboring.")
        return GROUP_SUB_WAIT_RECEIPT

    user = update.effective_user
    price = int(get_setting("student_group_subscription_price", "10000") or "10000")
    receipt = update.message.photo[-1].file_id
    req_id = save_group_post_request(user.id, user.username, user.full_name, receipt, price)

    admin_keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"groupsub_approve_{req_id}"),
        InlineKeyboardButton("❌ Rad etish", callback_data=f"groupsub_reject_{req_id}"),
    ]])
    caption = (
        f"\U0001F393 <b>Talabalar guruhiga yozish huquqi so'rovi</b> #{req_id}\n\n"
        f"\U0001F464 {esc(user.full_name)} (@{esc(user.username) or 'yo`q'})\n"
        f"\U0001F194 user_id: {user.id}\n"
        f"\U0001F4B0 Summasi: {price:,} so'm"
    )
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_photo(admin_id, receipt, caption=caption, parse_mode=ParseMode.HTML, reply_markup=admin_keyboard)
        except Exception:
            logger.exception("Adminga (%s) guruh-yozish-huquqi so'rovini yuborib bo'lmadi", admin_id)

    await update.message.reply_text(
        "✅ Chekingiz qabul qilindi va admin ko'rib chiqishi uchun yuborildi.\n\n"
        "Tasdiqlangach, guruhga yozish huquqingiz avtomatik ochiladi.",
        reply_markup=main_menu_keyboard(user.id),
    )
    return ConversationHandler.END


async def groupsub_approve_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not is_staff(query.from_user.id):
        await query.answer("Sizda ruxsat yo'q.", show_alert=True)
        return
    await query.answer()
    req_id = int(query.data.rsplit("_", 1)[1])
    days = int(get_setting("student_group_subscription_days", "30") or "30")
    user_id, expire_at = approve_group_post_request(req_id, days)
    try:
        await context.bot.send_message(
            user_id,
            f"✅ To'lovingiz tasdiqlandi! Talabalar guruhiga yozish huquqingiz faollashtirildi.\n"
            f"Muddati: <b>{expire_at[:10]}</b> gacha.",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        logger.exception("Foydalanuvchiga (%s) guruh-yozish-huquqi tasdiqlash xabarini yuborib bo'lmadi", user_id)
    try:
        old_caption = query.message.caption or ""
        await query.edit_message_caption(caption=old_caption + "\n\n✅ TASDIQLANDI", parse_mode=ParseMode.HTML)
    except Exception:
        logger.exception("Admin xabarini yangilab bo'lmadi (groupsub approve)")


async def groupsub_reject_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not is_staff(query.from_user.id):
        await query.answer("Sizda ruxsat yo'q.", show_alert=True)
        return
    await query.answer()
    req_id = int(query.data.rsplit("_", 1)[1])
    req = get_group_post_request(req_id)
    reject_group_post_request(req_id, "Admin rad etdi")
    if req:
        try:
            await context.bot.send_message(req["user_id"], "❌ To'lovingiz rad etildi. Savollar bo'lsa, adminga murojaat qiling.")
        except Exception:
            logger.exception("Foydalanuvchiga (%s) guruh-yozish-huquqi rad etish xabarini yuborib bo'lmadi", req["user_id"])
    try:
        old_caption = query.message.caption or ""
        await query.edit_message_caption(caption=old_caption + "\n\n❌ RAD ETILDI", parse_mode=ParseMode.HTML)
    except Exception:
        logger.exception("Admin xabarini yangilab bo'lmadi (groupsub reject)")


async def groupvouch_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Guruhdagi "✅ Ishonchli" tugmasi - har qanday guruh a'zosi (faqat
    o'zining elonidan tashqari, va bitta e'longa bir martadan) ovoz
    bera oladi. E'lon trusted_vouch_threshold (standart 5) ta XIL
    ovozga yetsa, e'lon EGASI doimiy "ishonchli e'lon beruvchi"
    ro'yxatiga (admin panelda ko'rinadigan) qo'shiladi."""
    query = update.callback_query
    listing_id = int(query.data.rsplit("_", 1)[1])
    voter_id = query.from_user.id

    listing = get_listing(listing_id)
    if not listing or listing["status"] != "approved":
        await query.answer("Bu e'lon endi faol emas.", show_alert=True)
        return
    if listing["user_id"] == voter_id:
        await query.answer("O'z e'loningizga ovoz bera olmaysiz.", show_alert=True)
        return
    if has_user_vouched(listing_id, voter_id):
        await query.answer("Siz bu e'longa allaqachon ovoz bergansiz. Rahmat!", show_alert=True)
        return

    save_vouch(listing_id, voter_id)
    await query.answer("✅ Ovozingiz uchun rahmat!")

    owner_id = listing["user_id"]
    if is_group_trusted_poster(owner_id):
        return
    threshold = int(get_setting("trusted_vouch_threshold", "5") or "5")
    if count_vouches_for_listing(listing_id) >= threshold:
        mark_group_trusted_poster(owner_id, listing.get("full_name"), listing.get("username"), listing_id)
        try:
            await context.bot.send_message(
                owner_id,
                "\U0001F31F Tabriklaymiz! Guruh a'zolari ishonchingizni tasdiqladi — "
                "siz endi <b>ishonchli e'lon beruvchilar</b> ro'yxatidasiz.",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            logger.exception("Ishonchli-poster xabarini (%s) yuborib bo'lmadi", owner_id)
        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    admin_id,
                    f"✅ Yangi ishonchli e'lon beruvchi: {esc(listing.get('full_name'))} "
                    f"(@{esc(listing.get('username')) or 'yo`q'}, user_id: {owner_id}) — "
                    f"e'lon #{listing_id} {threshold}+ ovoz oldi.",
                    parse_mode=ParseMode.HTML,
                )
            except Exception:
                logger.exception("Adminga (%s) ishonchli-poster xabarini yuborib bo'lmadi", admin_id)
