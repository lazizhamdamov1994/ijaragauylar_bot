"""
Global konstantalar: .env'dan olingan sozlamalar (common/config orqali),
suhbat holatlari (STATES), tugma matnlari (BTN_*), va bir nechta statik
lug'atlar (STEPS, SETTINGS_FIELDS).
"""
import logging
from zoneinfo import ZoneInfo

from common.config import ADMIN_IDS, ADMIN_USERNAME, BOT_TOKEN as TOKEN, CARD_HOLDER, CHANNEL_ID, CHANNEL_USERNAME, DASHBOARD_URL, DB_PATH, DEFAULT_SETTINGS as INITIAL_SETTINGS, MAX_DAILY_LISTINGS, MOD_DAILY_LISTINGS, STALE_CHECK_DAYS

logger = logging.getLogger(__name__)

# ============================= SOZLAMALAR (.env) =============================
# MUHIM: barcha .env o'qish endi common/config.py'da BITTA joyda (yuqorida
# import qilingan) - bu yerda alohida load_dotenv()/qayta import shart emas.

TASHKENT_TZ = ZoneInfo("Asia/Tashkent")  # Barcha rejalashtirilgan vazifalar shu vaqt mintaqasida ishlaydi (server UTCda bo'lsa ham)
MAX_PHOTOS = 10
MAX_VIDEOS = 1  # e'longa bitta qisqa video (masalan uy bo'ylab aylanib ko'rsatish) biriktirish mumkin
MAX_VIDEO_SIZE_BYTES = 50 * 1024 * 1024  # Telegram bot API orqali yuklab olish uchun amaliy xavfsiz chegara
PAGE_SIZE = 10

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ============================= HOLATLAR (STATES) =============================

(
    LISTING_TYPE_CHOICE,
    RENTAL_TYPE_CHOICE,
    QUICK_MANZIL,
    QUICK_NARX,
    MANZIL,
    MOLJAL,
    KIMLARGA,
    XONA,
    QULAYLIK,
    NARX,
    TELEFON,
    RASMLAR,
    TASDIQLASH,
    TOLOV_CHEK,
    SUB_WAIT_RECEIPT,
    ADMIN_REASON,
    ADMIN_SETTING_VALUE,
    GIFT_WAIT_USER,
    GIFT_WAIT_MONTHS,
    ADMIN_BLOCK_PHONE,
    ADMIN_BLOCK_REASON,
    CHECK_PHONE_WAIT,
    QUICK_TEXT,
    QUICK_PHONE,
    QUICK_PHOTOS,
    QUICK_CONFIRM,
    MOD_ADD_WAIT,
    CONTACT_INFO_WAIT,
    CONTACT_NOTE_WAIT,
    REQUEST_WAIT,
    USER_SEARCH_WAIT,
    LOCATION_WAIT,
    ADMIN_ADD_WAIT,
    LOCATION_OPTIONAL,
    SLIDESHOW_CONFIRM,
    EDIT_LISTING_VALUE,
    VIEWING_TIME_WAIT,
    DISTALIAS_ADD_WAIT,
    BOOST_RECEIPT_WAIT,
    QUICK_SLIDESHOW_CONFIRM,
    VIEWING_TIME_CONFIRM,
    FEEDBACK_TEXT,
    GROUP_SUB_WAIT_RECEIPT,
) = range(43)

BTN_ELON = "\U0001F4DD E'lon berish"
BTN_LISTINGS = "\U0001F4CB Mening e'lonlarim"
BTN_SUBSCRIPTION = "\U0001F513 Limit sotib olish"
BTN_GROUP_SUB = "\U0001F393 Guruhga yozish huquqi"
BTN_HELP = "\u2753 Yordam"
BTN_CHECK_PHONE = "\U0001F50D Raqamni tekshirish"
BTN_LOCATION_ALERT = "\U0001F514 Hudud bo'yicha xabar"
BTN_MY_LOCATIONS = "\U0001F4CD Mening lokatsiyalarim"
BTN_LISTINGS_MAP = "\U0001F5FA E'lonlar xaritasi"
BTN_ADMIN_PANEL = "\U0001F5A5 Admin Panel"
BTN_PUBLIC_MAP = "\U0001F5FA Barcha e'lonlar xaritasi"
BTN_CHANNEL = "\U0001F4E2 Kanalga o'tish"
BTN_STATS = "\U0001F4CA Statistika"
BTN_SUBSCRIBERS = "\U0001F465 Obunachilar"
BTN_SETTINGS = "\u2699\ufe0f Sozlamalar"
BTN_PENDING = "\U0001F553 Kutayotganlar"
BTN_BLOCKED = "\U0001F6AB Bloklangan raqamlar"
BTN_QUICK = "\u26a1 Tezkor e'lon"
BTN_MODERATORS = "\U0001F46E Moderatorlar"
BTN_FLAGGED = "\U0001F6A8 Shubhali faollik"
BTN_USER_SEARCH = "\U0001F50E Qidirish"
BTN_DISTRICT_ALIASES = "\U0001F5FA Tuman kalit so'zlari"
BTN_FEEDBACK = "\U0001F4AC Fikr qoldirish"

STEPS = [
    {
        "state": MANZIL, "field": "manzil",
        "prompt": "\U0001F4CD <b>Manzil</b> qaysi tuman/mahalla?\n<i>Masalan: Chilonzor tumani, 19-kvartal</i>",
        "kind": "text", "maxlen": 250,
    },
    {
        "state": MOLJAL, "field": "moljal",
        "prompt": "\U0001F3AF <b>Mo'ljal</b> — topish uchun qaysi bino/joy yaqinida?\n<i>Masalan: metro bekati yonida, «Maksim» do'koni qarshisida</i>",
        "kind": "text", "maxlen": 250,
    },
    {
        "state": KIMLARGA, "field": "kimlarga",
        "prompt": "\U0001F465 <b>Kimlarga beriladi?</b> (Кому сдаётся?)\n<i>Masalan: oilaga, talabalarga, ishlaydiganlarga</i>",
        "kind": "text", "maxlen": 150,
    },
    {
        "state": XONA, "field": "xona",
        "prompt": "\U0001F6CF <b>Nechta xonali?</b> (Сколько комнат?)\n<i>Masalan: 2 xona, studio</i>",
        "kind": "text", "maxlen": 60,
    },
    {"state": QULAYLIK, "field": "qulaylik", "prompt": "\u2705 <b>Sharoitlari</b> (Условия):", "kind": "text", "maxlen": 900},
    {
        "state": NARX, "field": "narx",
        "prompt": "\U0001F4B0 <b>Narxi</b> (Цена):\n<i>Masalan: 150$, 1.2 mln, kelishiladi</i>",
        "kind": "text", "maxlen": 200,
    },
    {"state": TELEFON, "field": "telefon", "prompt": "\U0001F4DE <b>Uy egasi raqami</b> (+998...):", "kind": "phone"},
]
TOTAL_DISPLAY_STEPS = 10

SETTINGS_FIELDS = {
    "listing_price": {"label": "\U0001F4B0 E'lon narxi", "hint": "Yangi narxni FAQAT raqamda yozing (so'mda). Masalan: 20000", "kind": "int"},
    "subscription_price": {"label": "\U0001F4B3 Obuna narxi (oylik)", "hint": "Yangi narxni FAQAT raqamda yozing (so'mda). Masalan: 20000", "kind": "int"},
    "subscription_days": {"label": "\U0001F4C5 Obuna necha kun", "hint": "Kunlar sonini yozing. Masalan: 30", "kind": "int"},
    "card_number": {"label": "\U0001F4B3 Karta raqami", "hint": "16 xonali karta raqamini yozing (bo'shliq bilan yoki bo'shliqsiz).", "kind": "card"},
    "subscriber_discount_percent": {"label": "\U0001F3AF Obunachi uchun e'lon chegirmasi (%)", "hint": "0 dan 100 gacha son yozing. Masalan: 25", "kind": "percent"},
    "free_views_enabled": {"label": "\U0001F381 Bepul ko'rish tizimi", "kind": "bool"},
    "free_views_count": {"label": "\U0001F381 Bepul ko'rish soni (yangi foydalanuvchi)", "hint": "Son yozing. Masalan: 2", "kind": "int"},
    "promote_limit_interval_hours": {
        "label": "\U0001F4E2 Limit reklama posti oralig'i (soat)",
        "hint": "Necha soatda bir marta kanalga «Limit» haqida reklama posti joylanishini yozing. Masalan: 2",
        "kind": "int",
    },
    "paid_repost_interval_hours": {
        "label": "\U0001F501 Pullik e'lonlarni qayta joylash oralig'i (soat)",
        "hint": "Pullik e'lonlar necha soatda bir marta kanalga qayta joylanishini yozing. Masalan: 3",
        "kind": "int",
    },
    "usd_to_som_rate": {
        "label": "\U0001F4B1 Dollar kursi (so'mda)",
        "hint": "1 dollar (yoki y.e.) necha so'm ekanini yozing - saytda «Eng arzon/qimmat» saralashda $ va so'm narxlarni solishtirish uchun ishlatiladi. Masalan: 12700",
        "kind": "int",
    },
    "ai_features_enabled": {
        "label": "\U0001F916 AI yordamchi funksiyalar",
        "kind": "bool",
    },
    "ai_auto_approve_free_listings": {
        "label": "\U0001F916 Bepul e'lonlarni AI avtomatik tasdiqlasin",
        "kind": "bool",
    },
    "ai_auto_approve_paid_listings": {
        "label": "\U0001F916 Pullik e'lonlarni AI avtomatik tasdiqlasin (chek mos kelsa)",
        "hint": "Yoqilsa, pullik e'lon uchun yuborilgan chek AI tomonidan summaga mos deb topilsa va boshqa foydalanuvchida ishlatilmagan bo'lsa - admin kutmasdan darhol kanalga joylanadi.",
        "kind": "bool",
    },
    "ai_ops_report_enabled": {
        "label": "\U0001F4C8 Kunlik AI boshqaruv hisoboti",
        "hint": "Yoqilsa, har kuni kechqurun AI tahlili + tavsiyalar bilan qisqa hisobot adminlarga yuboriladi.",
        "kind": "bool",
    },
    "ai_scam_extra_guidance": {
        "label": "\U0001F9E0 AI firibgarlik skriningiga qo'shimcha ko'rsatma",
        "hint": "Haftalik \"AI aniqlik tahlili\" xabarida AI o'zi tavsiya bergan qo'shimcha ko'rsatmani shu yerga ko'chiring - darhol kuchga kiradi. Bo'sh qoldirish mumkin.",
        "kind": "text_long",
    },
    "ai_receipt_extra_guidance": {
        "label": "\U0001F9E0 AI chek tekshiruviga qo'shimcha ko'rsatma",
        "hint": "AI turli bank/ilova (Click, Payme, Uzcard, Humo, bank ilovalari) formatidagi cheklarni noto'g'ri \"mos emas\" deb belgilasa, shu yerga tushuntirish yozing. Admin AI shubha bildirgan chekni baribir tasdiqlasa - bu maydon AVTOMATIK ravishda to'ldiriladi (qo'lda o'chirish/tahrirlash mumkin).",
        "kind": "text_long",
    },
    "listing_auto_delete_days": {
        "label": "\U0001F5D1 E'lonlarni avtomatik o'chirish muddati (kun)",
        "hint": "Egasi shu necha kun davomida \"hali bo'shmi?\" so'roviga javob bermasa (tasdiqlamasa), e'lon kanal/bazadan BUTUNLAY o'chiriladi (server joyini tejash uchun). Masalan: 30",
        "kind": "int",
    },
    "lucky_wheel_enabled": {
        "label": "\U0001F3B0 Kunlik \"Omad g'ildiragi\" o'yini",
        "hint": "Yoqilsa, har kuni kanalga \"Omadingizni sinab ko'ring\" posti avtomatik joylanadi va obunachilar bepul Limit (1/5/30 kun) yutib olishlari mumkin bo'ladi.",
        "kind": "bool",
    },
    "lucky_wheel_post_hour": {
        "label": "\U0001F3B0 Omad g'ildiragi - postni qaysi soatda joylash (0-23)",
        "hint": "Har kuni shu soatda (Toshkent vaqti) kanalga yangi o'yin posti avtomatik joylanadi. Masalan: 19",
        "kind": "int",
    },
    "lucky_wheel_attempts_per_day": {
        "label": "\U0001F3B0 Omad g'ildiragi - kuniga nechta urinish",
        "hint": "Bitta foydalanuvchi bir kunda nechta marta \"omadini sinashi\" mumkinligini yozing. Masalan: 3",
        "kind": "int",
    },
    "lucky_wheel_daily_cap_limit1": {
        "label": "\U0001F3B0 1-kunlik Limit - kuniga nechta kishi yutishi mumkin",
        "hint": "Shu sondan ortiq kishi bugun 1 kunlik bepul Limit yutolmaydi (necha kishi o'ynashidan qat'iy nazar). Masalan: 2",
        "kind": "int",
    },
    "lucky_wheel_daily_cap_view1": {
        "label": "\U0001F3B0 Bitta bepul ko'rish - kuniga nechta kishi yutishi mumkin",
        "hint": "Shu sondan ortiq kishi bugun \"1 marta bepul telefon ko'rish\" yutolmaydi. Masalan: 2",
        "kind": "int",
    },
    "lucky_wheel_weekly_cap_limit5": {
        "label": "\U0001F3B0 5-kunlik Limit - haftasiga nechta kishi yutishi mumkin",
        "hint": "Faqat hafta oxirida (shanba/yakshanba) berilishi mumkin. Masalan: 1",
        "kind": "int",
    },
    "lucky_wheel_monthly_cap_limit30": {
        "label": "\U0001F3B0 30-kunlik SUPER yutuq - oyiga nechta kishi yutishi mumkin",
        "hint": "Oyda shu sondan ortiq kishi 30 kunlik Limit yutolmaydi. Masalan: 1",
        "kind": "int",
    },
    "lucky_wheel_chance_limit1": {
        "label": "\U0001F3B0 1-kunlik Limit - har urinishdagi ehtimollik (%)",
        "hint": "Yuqoridagi kunlik joy hali bo'sh bo'lsa, har bir urinishda shu foiz bilan yutuq chiqadi. Masalan: 3",
        "kind": "text",
    },
    "lucky_wheel_chance_view1": {
        "label": "\U0001F3B0 Bitta bepul ko'rish - har urinishdagi ehtimollik (%)",
        "hint": "Masalan: 3",
        "kind": "text",
    },
    "lucky_wheel_chance_limit5": {
        "label": "\U0001F3B0 5-kunlik Limit - har urinishdagi ehtimollik (%)",
        "hint": "Faqat hafta oxirida ishlaydi. Masalan: 0.5",
        "kind": "text",
    },
    "lucky_wheel_chance_limit30": {
        "label": "\U0001F3B0 30-kunlik SUPER yutuq - har urinishdagi ehtimollik (%)",
        "hint": "Juda kam qiymat tavsiya qilinadi. Masalan: 0.1",
        "kind": "text",
    },
    "student_group_id": {
        "label": "\U0001F393 Talabalar guruhi - Telegram ID",
        "hint": "Guruhni yarating, botni admin qiling, so'ng guruh ID'sini shu yerga yozing (masalan: -1001234567890). Bo'sh bo'lsa - talabalar uchun e'lonlar guruhga joylanmaydi.",
        "kind": "text",
    },
    "student_group_invite_link": {
        "label": "\U0001F393 Talabalar guruhi - taklif havolasi",
        "hint": "Guruhga qo'shilish havolasi (masalan: https://t.me/+AbCdEf...) - asosiy kanaldagi reklama postida ishlatiladi.",
        "kind": "text",
    },
    "student_group_promo_interval_hours": {
        "label": "\U0001F393 Talabalar guruhi - reklama oralig'i (soat)",
        "hint": "Asosiy kanalga guruhga taklif qiluvchi post necha soatda bir marta joylanishi. Masalan: 2",
        "kind": "int",
    },
    "student_group_post_cooldown_minutes": {
        "label": "\U0001F393 Talabalar guruhi - e'lonlar orasidagi kutish (daqiqa)",
        "hint": "Bitta foydalanuvchi ketma-ket nechta daqiqada FAQAT bitta e'lon joylay oladi (spam/firibgarlikdan himoya). Masalan: 15",
        "kind": "int",
    },
    "student_group_subscription_price": {
        "label": "\U0001F393 Talabalar guruhi - yozish huquqi narxi (so'm)",
        "hint": "Guruhga TO'G'RIDAN-TO'G'RI yozish huquqi uchun OYLIK to'lov (umumiy Limit narxidan ALOHIDA, odatda ancha arzonroq). Masalan: 10000",
        "kind": "int",
    },
    "student_group_subscription_days": {
        "label": "\U0001F393 Talabalar guruhi - yozish huquqi muddati (kun)",
        "hint": "To'lov tasdiqlangandan keyin necha kunga yozish huquqi ochiladi. Masalan: 30",
        "kind": "int",
    },
    "student_group_paid_required": {
        "label": "\U0001F393 Talabalar guruhi - yozish PULLIKmi?",
        "hint": "YONIQ bo'lsa - faqat yozish huquqini sotib olganlar guruhga yoza oladi. O'CHIQ bo'lsa - HAMMA bepul yoza oladi (odamlar tizimga o'rganguncha vaqtincha o'chirib qo'yish uchun), lekin matn/makler-haqi tekshiruvlari va 15 daqiqalik kutish baribir ishlaydi.",
        "kind": "bool",
    },
    "auto_ban_report_threshold": {
        "label": "\U0001F6A8 Avtomatik bloklash - necha xil shikoyatdan keyin",
        "hint": "Bitta e'lon ustidan shuncha XIL foydalanuvchidan shikoyat tushsa, bot e'lon egasini AVTOMATIK bloklaydi. Masalan: 5",
        "kind": "int",
    },
    "trusted_vouch_threshold": {
        "label": "✅ Ishonchli deb belgilash - necha xil ovozdan keyin",
        "hint": "Talabalar guruhidagi bitta e'lon shuncha XIL foydalanuvchidan «✅ Ishonchli» ovoz olsa, e'lon EGASI doimiy «ishonchli e'lon beruvchi» ro'yxatiga qo'shiladi (admin panelda ko'rinadi). Masalan: 5",
        "kind": "int",
    },
    "ai_market_digest_enabled": {
        "label": "\U0001F4F0 Kunlik AI bozor tahlili posti",
        "hint": "Yoqilsa, har kuni kechqurun AI bozor tahlili loyihasini tayyorlab, tasdiqlash uchun adminlarga yuboradi (avtomatik e'lon qilinmaydi).",
        "kind": "bool",
    },
    "listing_boost_offer_enabled": {
        "label": "\U0001F680 «TOP'ga ko'tarish» taklifi",
        "hint": "Yoqilsa, bepul joylangan har bir e'lon egasiga kanalga joylangandan keyin uni pullik TOP aylanishiga ko'tarish taklifi yuboriladi (narxi «E'lon narxi» sozlamasi bilan bir xil).",
        "kind": "bool",
    },
    "fraud_auto_throttle_daily_reveals": {
        "label": "\U0001F6A8 Kunlik raqam ko'rish - avtomatik to'xtatish chegarasi",
        "hint": "Bitta foydalanuvchi bir kunda shuncha martadan ko'p «Uy egasi raqami» ko'rsa - u kunning qolgan qismida vaqtincha to'xtatiladi (ertasi kuni o'zi tiklanadi) va admin darhol xabar oladi. Ommaviy raqam yig'ish (masalan boshqa kanalga tarqatish uchun)ni real vaqtda to'xtatish uchun. 0 = o'chirish.",
        "kind": "int",
    },
    "instagram_auto_post_enabled": {
        "label": "\U0001F4F8 Instagram'ga avtomatik post",
        "hint": "Yoqilsa, kanalga joylangan har bir e'lon rasmlaridan avtomatik Reels video yasalib, Instagram'ga ham joylanadi (.env faylida INSTAGRAM_ACCESS_TOKEN va INSTAGRAM_BUSINESS_ACCOUNT_ID sozlangan bo'lishi shart - bo'lmasa bu yoqilgan bo'lsa ham hech narsa qilinmaydi).",
        "kind": "bool",
    },
    "instagram_daily_post_limit": {
        "label": "\U0001F4F8 Instagram - kunlik post chegarasi",
        "hint": "Instagram API cheklovidan (taxminan 25 post/kun) o'tib ketmaslik uchun. Chegaraga yetilsa, qolgan e'lonlar Instagram'ga joylanmaydi (faqat kanalga joylanadi), ertasi kuni avtomatik tiklanadi.",
        "kind": "int",
    },
}



