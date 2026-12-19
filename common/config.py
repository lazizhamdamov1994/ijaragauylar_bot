"""
Umumiy sozlamalar (.env) - BITTA joyda.
==========================================================================
Avval BOT_TOKEN, ADMIN_IDS va h.k. bot.py va dashboard.py'da ALOHIDA-ALOHIDA
o'qilardi (ba'zan hatto sal boshqacha mantiq bilan - masalan ADMIN_IDS
ikkalasida boshqacha filtrlanardi). Endi ikkalasi ham FAQAT shu fayldan
import qiladi - qiymatlar va nomlar ATAYIN eskisi bilan bir xil qoldirilgan,
shuning uchun serverdagi mavjud `.env` faylini o'zgartirish SHART EMAS.
"""
import hashlib
import os

from dotenv import load_dotenv

load_dotenv()

# ---- Telegram bot ----
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
CHANNEL_ID_RAW = os.getenv("CHANNEL_ID")
CHANNEL_ID = int(CHANNEL_ID_RAW) if CHANNEL_ID_RAW else None
CHANNEL_USERNAME = os.getenv("CHANNEL_USERNAME", "")
# MUHIM: eski dashboard.py'da ADMIN_IDS filtri (faqat raqamli qismlarni olish)
# bot.py'dagidan ko'ra qattiqroq edi - shu ikkoviga bitta, XAVFSIZROQ variant
# qo'llanildi (noto'g'ri/bo'sh yozuvlar sokin tashlab ketiladi).
ADMIN_IDS = [int(x) for x in (os.getenv("ADMIN_IDS", "") or "").split(",") if x.strip().lstrip("-").isdigit()]
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "your_admin_username")
BOT_USERNAME = os.getenv("BOT_USERNAME", "")
# @BotFather'da /newapp orqali ro'yxatdan o'tkazilgan Mini App'ning qisqa
# nomi (masalan "app") - shu bo'lsa, kanal postidagi "Uy egasi raqami"
# tugmasi (https://t.me/BOT/SHORTNAME?startapp=...) ZERO-HOP ochiladi -
# ya'ni bot chatiga sira kirmasdan, to'g'ridan-to'g'ri Mini App ochiladi
# (Telegram'ning "Direct Link Mini Apps" imkoniyati). Bo'sh bo'lsa, eski
# xatti-harakat (bot shaxsiy chatiga 1 qadamlik o'tish) saqlanadi.
MINI_APP_SHORT_NAME = os.getenv("MINI_APP_SHORT_NAME", "")

# ---- Veb-sayt ----
DASHBOARD_URL = os.getenv("DASHBOARD_URL", "").rstrip("/")
SITE_URL = DASHBOARD_URL  # dashboard.py'da shu nom bilan ishlatilgan
DASH_USER = os.getenv("DASHBOARD_USERNAME", "admin")
DASH_PASS = os.getenv("DASHBOARD_PASSWORD", "")
INSTAGRAM_URL = os.getenv("INSTAGRAM_URL", "https://www.instagram.com/ijaraga_uylar.uz/")

# ---- Google orqali kirish ("Sign in with Google") ----
# Google Cloud Console > "Clients"da yaratilgan OAuth Web client'ning
# ID/Secret'i - ikkalasi ham bo'lmasa, /login sahifasida Google tugmasi
# ko'rsatilmaydi (faqat Telegram orqali kirish ishlaydi, eskicha).
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")

# ---- Baza va limitlar ----
DB_PATH = os.getenv("DB_PATH", "elonlar.db")
MAX_DAILY_LISTINGS = int(os.getenv("MAX_DAILY_LISTINGS", "5"))
MOD_DAILY_LISTINGS = int(os.getenv("MOD_DAILY_LISTINGS", "50"))
STALE_CHECK_DAYS = int(os.getenv("STALE_CHECK_DAYS", "7"))

# ---- AI (Claude) - ixtiyoriy yordamchi funksiyalar uchun ----
# Kalit bo'sh bo'lsa, common/ai.py'dagi barcha funksiyalar jim ravishda
# None qaytaradi - eski (regex asosidagi) mantiq ishlayveradi, hech narsa
# sinmaydi.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")

# ---- To'lov ----
CARD_HOLDER = os.getenv("CARD_HOLDER", "")
CARD_NUMBER = os.getenv("CARD_NUMBER", "5614681434261669")

# `settings` jadvaliga BIRINCHI ishga tushishda yoziladigan standart qiymatlar
# (keyin admin panel/bot orqali o'zgartirilishi mumkin - shu yerdagilar faqat
# "hali bazada yo'q bo'lsa" ishlatiladi).
DEFAULT_SETTINGS = {
    "listing_price": os.getenv("LISTING_PRICE", "20000"),
    "subscription_price": os.getenv("SUBSCRIPTION_PRICE", "20000"),
    "subscription_days": os.getenv("SUBSCRIPTION_DAYS", "30"),
    "card_number": CARD_NUMBER,
    "subscriber_discount_percent": os.getenv("SUBSCRIBER_DISCOUNT_PERCENT", "25"),
    "free_views_enabled": "1",
    "free_views_count": "2",
    "promote_limit_interval_hours": os.getenv("PROMOTE_LIMIT_INTERVAL_HOURS", "2"),
    "paid_repost_interval_hours": os.getenv("PAID_REPOST_INTERVAL_HOURS", "3"),
    "usd_to_som_rate": os.getenv("USD_TO_SOM_RATE", "12700"),
    "ai_features_enabled": "0",
    "ai_auto_approve_free_listings": "0",
    "ai_auto_approve_paid_listings": "0",
    "ai_scam_extra_guidance": "",
    "ai_receipt_extra_guidance": "",
    "listing_boost_offer_enabled": "1",
    "fraud_auto_throttle_daily_reveals": "20",
    "listing_auto_delete_days": "30",
    # Talabalar uchun ijara guruhi - e'lonlar OCHIQ (uy egasi raqami bilan)
    # joylanadi, lekin yozish/e'lon joylash huquqi FAQAT faol Limit (oylik
    # obuna)ga ega foydalanuvchilarga beriladi.
    "student_group_id": os.getenv("STUDENT_GROUP_ID", ""),
    "student_group_invite_link": os.getenv("STUDENT_GROUP_INVITE_LINK", ""),
    "student_group_promo_interval_hours": "2",
    "student_group_post_cooldown_minutes": "15",
    # MUHIM: bu - guruhga TO'G'RIDAN-TO'G'RI yozish huquqi uchun ALOHIDA,
    # ancha arzonroq mahsulot - umumiy Limit (kanal uchun) narxi bilan
    # ARALASHTIRILMAYDI (common.db'dagi group_post_subscriptions jadvali
    # va is_group_post_subscribed() orqali butunlay mustaqil tekshiriladi).
    "student_group_subscription_price": "10000",
    "student_group_subscription_days": "30",
    "student_group_paid_required": "1",
    "auto_ban_report_threshold": "5",
    "trusted_vouch_threshold": "5",
}

# ---- Telegram orqali kirish (shaxsiy kabinet) ----
SESSION_SECRET = os.getenv("SESSION_SECRET") or hashlib.sha256((BOT_TOKEN + ":session-v1").encode()).hexdigest()
SESSION_COOKIE = "tg_session"
SESSION_MAX_AGE = 90 * 24 * 3600

# ---- Rasm keshi ----
PHOTO_CACHE_MAX_MB = int(os.getenv("PHOTO_CACHE_MAX_MB", "3072"))

# ---- SEO ----
GOOGLE_SITE_VERIFICATION = os.getenv("GOOGLE_SITE_VERIFICATION", "")
YANDEX_VERIFICATION = os.getenv("YANDEX_VERIFICATION", "")

# ---- Umumiy brend ----
SITE_NAME = "Ijaraga Uylar Maklersiz"
BRAND_SHORT = "Ijaraga Uylar"
