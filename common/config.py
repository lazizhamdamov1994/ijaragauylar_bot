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

# ---- Veb-sayt ----
DASHBOARD_URL = os.getenv("DASHBOARD_URL", "").rstrip("/")
SITE_URL = DASHBOARD_URL  # dashboard.py'da shu nom bilan ishlatilgan
DASH_USER = os.getenv("DASHBOARD_USERNAME", "admin")
DASH_PASS = os.getenv("DASHBOARD_PASSWORD", "")
INSTAGRAM_URL = os.getenv("INSTAGRAM_URL", "https://www.instagram.com/ijaraga_uylar.uz/")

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

# ---- Instagram (Meta Graph API) - tasdiqlangan e'lonlarni avtomatik Reels
# sifatida joylash uchun, ixtiyoriy. Bo'sh bo'lsa common/instagram.py jim
# ravishda hech narsa qilmaydi - BOT_TOKEN/ANTHROPIC_API_KEY bilan bir xil
# konventsiya: maskalash mexanizmi yo'qligi uchun DB-saqlanadigan
# sozlamalarga EMAS, faqat .env orqali kiritiladi.
INSTAGRAM_ACCESS_TOKEN = os.getenv("INSTAGRAM_ACCESS_TOKEN", "")
INSTAGRAM_BUSINESS_ACCOUNT_ID = os.getenv("INSTAGRAM_BUSINESS_ACCOUNT_ID", "")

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
    "ai_ops_report_enabled": "1",
    "ai_scam_extra_guidance": "",
    "ai_receipt_extra_guidance": "",
    "ai_market_digest_enabled": "1",
    "listing_boost_offer_enabled": "1",
    "fraud_auto_throttle_daily_reveals": "20",
    "instagram_auto_post_enabled": "0",
    "instagram_daily_post_limit": "25",
    "listing_auto_delete_days": "30",
    "lucky_wheel_enabled": "1",
    "lucky_wheel_post_hour": "19",
    "lucky_wheel_attempts_per_day": "3",
    # MUHIM: eski "lucky_wheel_prize_weights" (umumiy ehtimollik, cheklovsiz)
    # o'rniga - endi HAR BIR yutuq turi uchun QAT'IY kunlik/haftalik/oylik
    # "joy" (slot) soni bor. Joylar tugagach, o'sha davr tugamaguncha
    # boshqa HECH KIM shu turdagi yutuqni yutolmaydi (necha kishi
    # o'ynashidan qat'iy nazar).
    "lucky_wheel_daily_cap_limit1": "2",
    "lucky_wheel_daily_cap_view1": "2",
    "lucky_wheel_weekly_cap_limit5": "1",
    "lucky_wheel_monthly_cap_limit30": "1",
    # Yuqoridagi "joy" bo'sh bo'lsa, HAR BIR urinishda shu foizda yutuq
    # chiqadi (0-100 oralig'ida, kasr ham bo'lishi mumkin, masalan "0.5").
    "lucky_wheel_chance_limit1": "3",
    "lucky_wheel_chance_view1": "3",
    "lucky_wheel_chance_limit5": "0.5",
    "lucky_wheel_chance_limit30": "0.1",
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
