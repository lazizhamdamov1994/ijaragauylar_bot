"""
Umumiy baza qatlami - BITTA joyda.
==========================================================================
Avval bot.py'da `init_db()`/`migrate_db()` va dashboard.py'da
`init_tracking_tables()` ALOHIDA-ALOHIDA jadval yaratardi (bir xil
`elonlar.db` faylida) - endi ikkalasi ham shu yerdagi BITTA sxemadan
foydalanadi. Jadval/ustun nomlari ATAYIN eskisi bilan bir xil qoldirilgan -
mavjud serverdagi bazani o'chirish yoki qo'lda migratsiya qilish SHART EMAS,
`init_schema()`/`migrate_schema()` idempotent (necha marta chaqirilsa ham
xavfsiz).
"""
import json
import logging
import sqlite3
from datetime import datetime, timedelta

from common.config import DB_PATH, DEFAULT_SETTINGS

logger = logging.getLogger(__name__)


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    # MUHIM (Bosqich 1A - majburiy texnik tuzatish):
    # - journal_mode=WAL: bot (yozuvchi) va sayt (o'quvchi) bir vaqtda
    #   bazaga kirganda "database is locked" xatosini kamaytiradi -
    #   WAL rejimida o'qish va yozish bir-birini deyarli to'sqinlik
    #   qilmaydi (eski rejimda yozuv butun bazani qulflardi).
    # - busy_timeout=5000: agar baribir qulflanish bo'lsa, SQLite darhol
    #   xato qaytarmasdan, 5 soniyagacha kutib, qulf ochilishini kutadi.
    # - foreign_keys=ON: SQLite'da standart o'chirilgan - yoqilmasa,
    #   xato (tog'ri) ma'lumotlarga ishora qiluvchi yozuvlar "silkib"
    #   yozilib qolishi mumkin edi.
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def safe_parse_dt(value):
    """Bazadagi sana-vaqt matnini xavfsiz o'qiydi. Eski/nostandart formatdagi
    yozuvlar uchun (masalan qo'lda tuzatilgan yozuvlar) None qaytaradi,
    dastur hech qachon shu sabab bilan qulamasligi kerak."""
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except (ValueError, TypeError):
            continue
    return None


def init_schema() -> None:
    """Botga kerak BARCHA jadvallar + saytga kerak qo'shimcha (kuzatuv)
    jadvallar - bittada. CREATE TABLE IF NOT EXISTS bo'lgani uchun ikkala
    jarayon ham ishga tushishda xavfsiz chaqirishi mumkin."""
    conn = db()
    conn.execute(
        """CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY, username TEXT, full_name TEXT, phone TEXT, created_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS listings (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, username TEXT, full_name TEXT,
            sender_phone TEXT, manzil TEXT, moljal TEXT, kimlarga TEXT, xona TEXT, qulaylik TEXT, narx TEXT,
            telefon TEXT, photos TEXT, payment_receipt TEXT, price_charged INTEGER, status TEXT DEFAULT 'pending',
            reject_reason TEXT, channel_msg_id INTEGER, created_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, receipt_photo TEXT, months INTEGER DEFAULT 1,
            price_charged INTEGER, target_listing_id INTEGER, status TEXT DEFAULT 'pending', reject_reason TEXT,
            created_at TEXT, approved_at TEXT, expire_at TEXT)"""
    )
    # MUHIM: bu umumiy "subscriptions" (Limit) jadvalidan BUTUNLAY ALOHIDA -
    # talabalar guruhiga TO'G'RIDAN-TO'G'RI yozish huquqi ancha arzonroq,
    # mustaqil mahsulot (student_group_subscription_price/_days sozlamalari),
    # shuning uchun umumiy Limit (kanal uchun, ancha qimmat) bilan hech qachon
    # aralashtirilmasligi uchun o'z jadvali va o'z is_group_post_subscribed()
    # tekshiruviga ega.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS group_post_subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, username TEXT, full_name TEXT,
            receipt_photo TEXT, price_charged INTEGER, status TEXT DEFAULT 'pending', reject_reason TEXT,
            created_at TEXT, approved_at TEXT, expire_at TEXT)"""
    )
    conn.execute("""CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)""")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS blocked_phones (
            phone TEXT PRIMARY KEY, reason TEXT, blocked_by INTEGER, blocked_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS moderators (
            user_id INTEGER PRIMARY KEY, added_by INTEGER, added_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS extra_admins (
            user_id INTEGER PRIMARY KEY, added_by INTEGER, added_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS channel_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL, posted_at TEXT, buttons_fixed INTEGER DEFAULT 0)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS location_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, location TEXT, created_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS listing_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            reason TEXT, created_at TEXT)"""
    )
    # MUHIM: "Etiroz" (listing_reports) ning qarama-qarshisi - guruh
    # a'zolari bir-birining e'lonini "✅ Ishonchli" deb ovoz berib
    # tasdiqlashi (listing_vouches). Bitta e'lon admin belgilagan
    # chegaraga (trusted_vouch_threshold) yetgan ovoz olsa, e'lon EGASI
    # doimiy "ishonchli e'lon beruvchi" ro'yxatiga (group_trusted_posters)
    # qo'shiladi - bu umumiy is_trusted_poster() (helpers.py, e'lonlar
    # sonidan avtomatik hisoblanadigan)dan BUTUNLAY ALOHIDA, faqat
    # talabalar guruhi uchun, odamlarning o'zi tasdiqlagan ro'yxat.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS listing_vouches (
            id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER NOT NULL, voter_user_id INTEGER NOT NULL,
            created_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS group_trusted_posters (
            user_id INTEGER PRIMARY KEY, full_name TEXT, username TEXT,
            source_listing_id INTEGER, trusted_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS phone_reveals (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, listing_id INTEGER NOT NULL, revealed_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS paywall_hits (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, listing_id INTEGER, hit_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS phone_check_uses (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, checked_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS banned_users (
            user_id INTEGER PRIMARY KEY, reason TEXT, banned_by INTEGER, banned_at TEXT)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS receipt_hashes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, phash TEXT, user_id INTEGER, context_label TEXT,
            ref_id INTEGER, created_at TEXT)"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_receipt_hashes_phash ON receipt_hashes(phash)")
    # ---- Faqat sayt (dashboard) ishlatadigan kuzatuv jadvallari ----
    conn.execute("""CREATE TABLE IF NOT EXISTS map_views (id INTEGER PRIMARY KEY AUTOINCREMENT, viewed_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS map_clicks (id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER NOT NULL, clicked_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS site_visits (
        id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT, ip TEXT, country TEXT, city TEXT,
        device TEXT, browser TEXT, referrer TEXT, visited_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS subarenda_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, full_name TEXT, phone TEXT,
        manzil TEXT, xona TEXT, narx_talab TEXT, status TEXT DEFAULT 'yangi', created_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS listing_inquiries (
        id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER, owner_user_id INTEGER,
        name TEXT, phone TEXT, message TEXT, status TEXT DEFAULT 'yangi', created_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS web_listing_submissions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ip TEXT, created_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS favorites (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, listing_id INTEGER NOT NULL,
        created_at TEXT, UNIQUE(user_id, listing_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS support_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, username TEXT, full_name TEXT,
        message TEXT, status TEXT DEFAULT 'yangi', admin_reply TEXT, created_at TEXT, replied_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS user_notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT, body TEXT,
        is_read INTEGER DEFAULT 0, created_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS listing_price_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER NOT NULL,
        old_narx TEXT, new_narx TEXT, changed_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS viewing_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
        requested_time TEXT, status TEXT DEFAULT 'pending', created_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS district_aliases (
        id INTEGER PRIMARY KEY AUTOINCREMENT, alias TEXT NOT NULL UNIQUE, district TEXT NOT NULL,
        added_by INTEGER, added_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ai_usage_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, feature TEXT NOT NULL, input_tokens INTEGER DEFAULT 0,
        output_tokens INTEGER DEFAULT 0, cost_usd REAL DEFAULT 0, ok INTEGER DEFAULT 1, created_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ai_chat_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_key TEXT NOT NULL, platform TEXT NOT NULL, created_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ai_feedback_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER NOT NULL, was_flagged INTEGER DEFAULT 0,
        moderator_decision TEXT NOT NULL, created_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS usd_rate_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, rate INTEGER NOT NULL, recorded_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS district_price_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, district TEXT NOT NULL, avg_price_som INTEGER NOT NULL,
        listing_count INTEGER NOT NULL, recorded_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS valuation_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_key TEXT NOT NULL, platform TEXT NOT NULL,
        district TEXT, xona TEXT, condition_text TEXT, price_low TEXT, price_high TEXT,
        reasoning TEXT, confidence TEXT, created_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS valuation_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, platform TEXT NOT NULL,
        district TEXT, xona TEXT, condition_text TEXT, photo_file_ids TEXT, receipt_file_id TEXT,
        status TEXT DEFAULT 'pending', created_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS market_digests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL, status TEXT DEFAULT 'draft',
        created_at TEXT, posted_at TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS boost_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
        price INTEGER NOT NULL, receipt_file_id TEXT, status TEXT DEFAULT 'pending', created_at TEXT)""")
    # AI chekni shubhali deb belgilagan, lekin admin baribir haqiqiy deb
    # tasdiqlagan holatlar - shu orqali AI turli bank/ilova formatlaridagi
    # cheklarni "o'rganib boradi" (common/receipt_security.py'dagi
    # append_receipt_guidance() orqali ai_receipt_extra_guidance sozlamasiga
    # avtomatik qo'shiladi).
    conn.execute("""CREATE TABLE IF NOT EXISTS receipt_feedback_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, payment_type TEXT NOT NULL, payment_ref_id INTEGER NOT NULL,
        ai_matched INTEGER, ai_note TEXT, admin_decision TEXT NOT NULL, created_at TEXT)""")
    # Windows desktop admin dasturi uchun token-asosli autentifikatsiya -
    # brauzer cookie-sessiyasi yo'q, shuning uchun admin botdan /desktop_token
    # buyrug'i bilan bitta marta token olib, dasturga kiritadi.
    conn.execute("""CREATE TABLE IF NOT EXISTS desktop_tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, token TEXT NOT NULL UNIQUE,
        created_at TEXT, last_used_at TEXT)""")
    # Instagram'ga avtomatik joylangan postlar jurnali - kunlik chegarani
    # hisoblash (common/instagram.py: is_instagram_posting_throttled) uchun.
    conn.execute("""CREATE TABLE IF NOT EXISTS instagram_posts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER NOT NULL, media_id TEXT,
        posted_at TEXT)""")
    # Kunlik "Omad g'ildiragi" o'yini - har bir urinish shu yerga yoziladi,
    # kuniga nechta urinish ishlatilgani ham shu jadvaldan hisoblanadi
    # (bir foydalanuvchi/bir kun bo'yicha COUNT(*)).
    conn.execute("""CREATE TABLE IF NOT EXISTS lucky_wheel_spins (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, full_name TEXT, username TEXT,
        spin_date TEXT NOT NULL, prize_days INTEGER NOT NULL DEFAULT 0,
        prize_type TEXT NOT NULL DEFAULT 'none', created_at TEXT)""")
    # Mijozlar fikri (testimonial) - foydalanuvchi yuborgan fikr, admin
    # tasdiqlasa kanalga post sifatida joylash imkoni bilan.
    conn.execute("""CREATE TABLE IF NOT EXISTS testimonials (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, full_name TEXT, username TEXT,
        text TEXT, photo_file_id TEXT, status TEXT NOT NULL DEFAULT 'pending',
        channel_message_id INTEGER, created_at TEXT, reviewed_at TEXT)""")
    # Veb-sayt bosh sahifasidagi banner karuseli - admin panel orqali
    # boshqariladi (rasm Telegram'ga yuklanib file_id sifatida saqlanadi,
    # /photo/{file_id} orqali ko'rsatiladi - alohida fayl saqlash shart emas).
    conn.execute("""CREATE TABLE IF NOT EXISTS banners (
        id INTEGER PRIMARY KEY AUTOINCREMENT, photo_file_id TEXT NOT NULL,
        title TEXT, subtitle TEXT, link_url TEXT,
        sort_order INTEGER NOT NULL DEFAULT 0, is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT)""")
    conn.commit()
    conn.close()


def migrate_schema() -> None:
    """Eski bazalarga yangi ustunlarni qo'shadi (mavjud bo'lsa o'tkazib
    yuboriladi) - shu jumladan HAR IKKALA jarayonga kerak bo'lgan
    `listings.source`/`listings.rental_type`."""
    conn = db()
    for table, needed in (
        ("listings", {
            "sender_phone": "TEXT", "payment_receipt": "TEXT", "price_charged": "INTEGER",
            "is_quick": "INTEGER DEFAULT 0", "raw_text": "TEXT", "last_confirmed_at": "TEXT",
            "expired": "INTEGER DEFAULT 0", "stale_reports": "INTEGER DEFAULT 0", "receipt_warning": "TEXT",
            "ai_scam_warning": "TEXT", "receipt_phash": "TEXT",
            "buttons_fixed": "INTEGER DEFAULT 0", "latitude": "REAL", "longitude": "REAL",
            "category": "TEXT DEFAULT 'egadan'", "rental_type": "TEXT DEFAULT 'uzoq_muddat'",
            "source": "TEXT DEFAULT 'bot'", "videos": "TEXT",
        }),
        ("subscriptions", {"months": "INTEGER DEFAULT 1", "price_charged": "INTEGER", "target_listing_id": "INTEGER", "receipt_warning": "TEXT", "receipt_phash": "TEXT"}),
        ("valuation_payments", {"receipt_warning": "TEXT", "receipt_phash": "TEXT"}),
        ("boost_payments", {"receipt_warning": "TEXT", "receipt_phash": "TEXT"}),
        ("users", {"free_views_used": "INTEGER DEFAULT 0", "bonus_views": "INTEGER DEFAULT 0", "referred_by": "INTEGER", "referral_bonus_given": "INTEGER DEFAULT 0"}),
        ("listing_inquiries", {"sender_user_id": "INTEGER"}),
        ("moderators", {"is_super": "INTEGER DEFAULT 0"}),
        ("lucky_wheel_spins", {"prize_type": "TEXT DEFAULT 'none'"}),
    ):
        existing = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
        for col, coltype in needed.items():
            if col not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype}")
                logger.info("Migratsiya: '%s' jadvaliga '%s' ustuni qo'shildi", table, col)
    conn.commit()
    conn.close()


def seed_settings() -> None:
    conn = db()
    for key, value in DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()


def init_and_migrate() -> None:
    """Ikkala jarayon ham ishga tushishda shu BITTA funksiyani chaqiradi."""
    init_schema()
    migrate_schema()
    seed_settings()


def get_setting(key: str, default: str = None) -> str:
    """`default` berilmasa - `common.config.DEFAULT_SETTINGS`dagi qiymatga
    tushadi (bot.py'ning eski xatti-harakati); `default` berilsa - aynan shu
    qiymat ishlatiladi (dashboard.py'ning eski xatti-harakati). Ikkala eski
    chaqiruv uslubi ham o'zgarishsiz ishlayveradi."""
    conn = db()
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    conn.close()
    if row and row["value"] is not None:
        return row["value"]
    if default is not None:
        return default
    return DEFAULT_SETTINGS.get(key, "")


def set_setting(key: str, value: str) -> None:
    conn = db()
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()


def is_subscribed(user_id: int):
    """`subscriptions` jadvali bot va sayt uchun UMUMIY - shuning uchun bot
    orqali sotib olingan Limit saytda ham, aksincha ham darhol ko'rinadi."""
    conn = db()
    row = conn.execute(
        "SELECT expire_at FROM subscriptions WHERE user_id = ? AND status = 'approved' ORDER BY expire_at DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    conn.close()
    if not row or not row["expire_at"]:
        return False, None
    expire = safe_parse_dt(row["expire_at"])
    if expire is None:
        return False, None
    return expire > datetime.now(), row["expire_at"]


def is_group_post_subscribed(user_id: int):
    """MUHIM: umumiy Limit (is_subscribed)dan BUTUNLAY ALOHIDA - talabalar
    guruhiga to'g'ridan-to'g'ri yozish huquqi uchun mustaqil, arzonroq
    oylik to'lov. Ikkisini ARALASHTIRMASLIK kerak (aks holda arzon
    guruh-to'lovi bilan qimmat umumiy Limit huquqi "bepul" ochilib qoladi)."""
    conn = db()
    row = conn.execute(
        "SELECT expire_at FROM group_post_subscriptions WHERE user_id = ? AND status = 'approved' ORDER BY expire_at DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    conn.close()
    if not row or not row["expire_at"]:
        return False, None
    expire = safe_parse_dt(row["expire_at"])
    if expire is None:
        return False, None
    return expire > datetime.now(), row["expire_at"]


def save_group_post_request(user_id: int, username, full_name, receipt_photo: str, price_charged: int) -> int:
    conn = db()
    cur = conn.execute(
        "INSERT INTO group_post_subscriptions (user_id, username, full_name, receipt_photo, price_charged, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
        (user_id, username, full_name, receipt_photo, price_charged, now_str()),
    )
    conn.commit()
    req_id = cur.lastrowid
    conn.close()
    return req_id


def get_group_post_request(req_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM group_post_subscriptions WHERE id = ?", (req_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def approve_group_post_request(req_id: int, days: int):
    req = get_group_post_request(req_id)
    expire_at = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    conn.execute(
        "UPDATE group_post_subscriptions SET status = 'approved', approved_at = ?, expire_at = ? WHERE id = ?",
        (now_str(), expire_at, req_id),
    )
    conn.commit()
    conn.close()
    return req["user_id"], expire_at


def reject_group_post_request(req_id: int, reason: str) -> None:
    conn = db()
    conn.execute("UPDATE group_post_subscriptions SET status = 'rejected', reject_reason = ? WHERE id = ?", (reason, req_id))
    conn.commit()
    conn.close()


def count_today_lucky_wheel_spins(user_id: int, spin_date: str) -> int:
    conn = db()
    n = conn.execute(
        "SELECT COUNT(*) c FROM lucky_wheel_spins WHERE user_id = ? AND spin_date = ?", (user_id, spin_date)
    ).fetchone()["c"]
    conn.close()
    return n


def record_lucky_wheel_spin(user_id: int, full_name: str, username: str, spin_date: str, prize_days: int, prize_type: str = "none") -> None:
    conn = db()
    conn.execute(
        "INSERT INTO lucky_wheel_spins (user_id, full_name, username, spin_date, prize_days, prize_type, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, full_name, username, spin_date, prize_days, prize_type, now_str()),
    )
    conn.commit()
    conn.close()


def get_lucky_wheel_winners(spin_date: str) -> list:
    conn = db()
    rows = conn.execute(
        "SELECT user_id, full_name, username, prize_days, prize_type FROM lucky_wheel_spins "
        "WHERE spin_date = ? AND prize_type != 'none' ORDER BY prize_days DESC, id ASC",
        (spin_date,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def count_prize_winners_since(prize_type: str, since_date: str) -> int:
    """Berilgan sanadan buyon (shu sana ham hisobga olinadi) muayyan
    yutuq turini NECHTA ALOHIDA foydalanuvchi yutganini hisoblaydi -
    kunlik/haftalik/oylik kvotani tekshirish uchun (masalan "bugun
    kuniga 2 tadan ortiq 1-kunlik Limit berilmasin")."""
    conn = db()
    n = conn.execute(
        "SELECT COUNT(DISTINCT user_id) c FROM lucky_wheel_spins WHERE prize_type = ? AND spin_date >= ?",
        (prize_type, since_date),
    ).fetchone()["c"]
    conn.close()
    return n


def user_already_won_today(user_id: int, today: str) -> bool:
    """Bitta foydalanuvchi bir kunda faqat BIR MARTA yutishi mumkin -
    qolgan urinishlari bo'lsa ham, bugun allaqachon yutgan bo'lsa yangi
    yutuq berilmaydi (omad boshqa odamlarga ham tegishi uchun)."""
    conn = db()
    row = conn.execute(
        "SELECT 1 FROM lucky_wheel_spins WHERE user_id = ? AND spin_date = ? AND prize_type != 'none' LIMIT 1",
        (user_id, today),
    ).fetchone()
    conn.close()
    return row is not None


def user_bonus_views(user_id: int) -> int:
    conn = db()
    row = conn.execute("SELECT bonus_views FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return (row["bonus_views"] or 0) if row else 0


def grant_bonus_view(user_id: int) -> None:
    conn = db()
    conn.execute("UPDATE users SET bonus_views = COALESCE(bonus_views, 0) + 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()


def consume_bonus_view(user_id: int) -> None:
    conn = db()
    conn.execute("UPDATE users SET bonus_views = MAX(COALESCE(bonus_views, 0) - 1, 0) WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()


def get_lucky_wheel_streak_days(user_id: int, today: str) -> int:
    """Foydalanuvchi BUGUNGI kundan OLDIN nechta kun ketma-ket o'yinda
    qatnashganini hisoblaydi (bugungi kun hisobga olinmaydi - bu funksiya
    birinchi urinishdan oldin chaqiriladi, shuning uchun "bugun" hali
    hisobga kirmaydi). Natija - bugun qo'shimcha urinish berish uchun
    ishlatiladi (streak bonus)."""
    conn = db()
    rows = conn.execute(
        "SELECT DISTINCT spin_date FROM lucky_wheel_spins WHERE user_id = ? ORDER BY spin_date DESC LIMIT 60",
        (user_id,),
    ).fetchall()
    conn.close()
    dates = {r["spin_date"] for r in rows}
    streak = 0
    cursor = datetime.strptime(today, "%Y-%m-%d") - timedelta(days=1)
    while cursor.strftime("%Y-%m-%d") in dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def create_banner(photo_file_id: str, title: str, subtitle: str, link_url: str) -> int:
    conn = db()
    next_order = conn.execute("SELECT COALESCE(MAX(sort_order), -1) + 1 n FROM banners").fetchone()["n"]
    cur = conn.execute(
        "INSERT INTO banners (photo_file_id, title, subtitle, link_url, sort_order, is_active, created_at) "
        "VALUES (?, ?, ?, ?, ?, 1, ?)",
        (photo_file_id, title, subtitle, link_url, next_order, now_str()),
    )
    conn.commit()
    banner_id = cur.lastrowid
    conn.close()
    return banner_id


def list_banners(active_only: bool = False) -> list:
    conn = db()
    query = "SELECT * FROM banners"
    if active_only:
        query += " WHERE is_active = 1"
    query += " ORDER BY sort_order ASC, id ASC"
    rows = conn.execute(query).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_banner(banner_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM banners WHERE id = ?", (banner_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def update_banner(banner_id: int, **fields) -> None:
    if not fields:
        return
    allowed = {"photo_file_id", "title", "subtitle", "link_url", "is_active"}
    cols = [k for k in fields if k in allowed]
    if not cols:
        return
    conn = db()
    conn.execute(
        f"UPDATE banners SET {', '.join(f'{c} = ?' for c in cols)} WHERE id = ?",
        [fields[c] for c in cols] + [banner_id],
    )
    conn.commit()
    conn.close()


def delete_banner(banner_id: int) -> None:
    conn = db()
    conn.execute("DELETE FROM banners WHERE id = ?", (banner_id,))
    conn.commit()
    conn.close()


def reorder_banners(ordered_ids: list) -> None:
    conn = db()
    conn.executemany(
        "UPDATE banners SET sort_order = ? WHERE id = ?",
        [(i, banner_id) for i, banner_id in enumerate(ordered_ids)],
    )
    conn.commit()
    conn.close()


def save_testimonial(user_id: int, full_name: str, username: str, text: str, photo_file_id: str = None) -> int:
    conn = db()
    cur = conn.execute(
        "INSERT INTO testimonials (user_id, full_name, username, text, photo_file_id, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, 'pending', ?)",
        (user_id, full_name, username, text, photo_file_id, now_str()),
    )
    conn.commit()
    testimonial_id = cur.lastrowid
    conn.close()
    return testimonial_id


def get_testimonial(testimonial_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM testimonials WHERE id = ?", (testimonial_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def update_testimonial_status(testimonial_id: int, status: str) -> None:
    conn = db()
    conn.execute(
        "UPDATE testimonials SET status = ?, reviewed_at = ? WHERE id = ?",
        (status, now_str(), testimonial_id),
    )
    conn.commit()
    conn.close()


def set_testimonial_channel_post(testimonial_id: int, message_id: int) -> None:
    conn = db()
    conn.execute("UPDATE testimonials SET channel_message_id = ? WHERE id = ?", (message_id, testimonial_id))
    conn.commit()
    conn.close()


def get_lucky_wheel_leaderboard(since_date: str, limit: int = 5) -> list:
    """Berilgan sanadan buyon ENG KO'P yutgan foydalanuvchilar (umumiy
    yutilgan kun soni bo'yicha) - haftalik/oylik reyting posti uchun."""
    conn = db()
    rows = conn.execute(
        "SELECT user_id, full_name, username, COUNT(*) wins, SUM(prize_days) total_days "
        "FROM lucky_wheel_spins WHERE spin_date >= ? AND prize_type != 'none' "
        "GROUP BY user_id ORDER BY total_days DESC, wins DESC LIMIT ?",
        (since_date, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def grant_bonus_subscription_days(user_id: int, days: int) -> str:
    """Yutuq sifatida bepul Limit (obuna) beradi - mavjud `subscriptions`
    jadvalidan foydalanadi, shuning uchun bot/sayt/admin panelning BARCHA
    joylarida ("Siz faol limitga egasiz" chegirmasi, saytdagi is_web_subscribed
    va h.k.) darhol, qo'shimcha kod yozmasdan ishlay boshlaydi.

    MUHIM: agar foydalanuvchida hali tugamagan limit bo'lsa, yangi kunlar
    UNING USTIGA qo'shiladi (hozirgi muddat yo'qolmaydi) - aks holda yutuq
    ba'zan foydalanuvchini ZARARGA uchratib qo'yardi (masalan 20 kun qolgan
    odam 1 kunlik yutuqni yutsa)."""
    active, current_expire = is_subscribed(user_id)
    base = datetime.now()
    if active and current_expire:
        parsed = safe_parse_dt(current_expire)
        if parsed and parsed > base:
            base = parsed
    expire_at = (base + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    conn.execute(
        "INSERT INTO subscriptions (user_id, months, price_charged, status, created_at, approved_at, expire_at) "
        "VALUES (?, 0, 0, 'approved', ?, ?, ?)",
        (user_id, now_str(), now_str(), expire_at),
    )
    conn.commit()
    conn.close()
    return expire_at


def get_blocked_phone(phone: str):
    conn = db()
    row = conn.execute("SELECT * FROM blocked_phones WHERE phone = ?", (phone,)).fetchone()
    conn.close()
    return dict(row) if row else None


def is_phone_blocked(phone: str) -> bool:
    return get_blocked_phone(phone) is not None


def count_today_instagram_posts() -> int:
    """Instagram API'ning taxminiy kunlik post chegarasidan (~25/kun)
    o'tib ketmaslik uchun - common/instagram.py: is_instagram_posting_throttled."""
    since = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    n = conn.execute(
        "SELECT COUNT(*) c FROM instagram_posts WHERE posted_at >= ?", (since,)
    ).fetchone()["c"]
    conn.close()
    return n


def log_instagram_post(listing_id: int, media_id: str | None) -> None:
    conn = db()
    conn.execute(
        "INSERT INTO instagram_posts (listing_id, media_id, posted_at) VALUES (?, ?, ?)",
        (listing_id, media_id, now_str()),
    )
    conn.commit()
    conn.close()


def set_boost_payment_receipt_warning(payment_id: int, warning: str) -> None:
    conn = db()
    conn.execute("UPDATE boost_payments SET receipt_warning = ? WHERE id = ?", (warning, payment_id))
    conn.commit()
    conn.close()


def save_boost_payment(listing_id: int, user_id: int, price: int, receipt_file_id: str) -> int:
    conn = db()
    cur = conn.execute(
        "INSERT INTO boost_payments (listing_id, user_id, price, receipt_file_id, status, created_at) VALUES (?, ?, ?, ?, 'pending', ?)",
        (listing_id, user_id, price, receipt_file_id, now_str()),
    )
    conn.commit()
    payment_id = cur.lastrowid
    conn.close()
    return payment_id


def get_boost_payment(payment_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM boost_payments WHERE id = ?", (payment_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def update_boost_payment_status(payment_id: int, status: str) -> None:
    conn = db()
    conn.execute("UPDATE boost_payments SET status = ? WHERE id = ?", (status, payment_id))
    conn.commit()
    conn.close()


def boost_listing_to_top(listing_id: int, price: int) -> None:
    """Mavjud (allaqachon joylangan) bepul e'lonni TOP aylanishiga
    qo'shadi - yangi e'lon yaratmaydi, faqat `price_charged`ni
    yangilaydi (bu maydon `job_repost_paid_listings`ning yagona
    mezoni)."""
    conn = db()
    conn.execute("UPDATE listings SET price_charged = ? WHERE id = ?", (price, listing_id))
    conn.commit()
    conn.close()


def save_market_digest(content: str) -> int:
    conn = db()
    conn.execute(
        "INSERT INTO market_digests (content, status, created_at) VALUES (?, 'draft', ?)",
        (content, now_str()),
    )
    digest_id = conn.execute("SELECT last_insert_rowid() id").fetchone()["id"]
    conn.commit()
    conn.close()
    return digest_id


def get_market_digest(digest_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM market_digests WHERE id = ?", (digest_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def update_market_digest_status(digest_id: int, status: str, posted_at: str = None) -> None:
    conn = db()
    if posted_at:
        conn.execute("UPDATE market_digests SET status = ?, posted_at = ? WHERE id = ?", (status, posted_at, digest_id))
    else:
        conn.execute("UPDATE market_digests SET status = ? WHERE id = ?", (status, digest_id))
    conn.commit()
    conn.close()


def list_posted_market_digests(limit: int = 20) -> list:
    conn = db()
    rows = conn.execute(
        "SELECT * FROM market_digests WHERE status = 'posted' ORDER BY posted_at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def log_ai_feedback(listing_id: int, was_flagged: bool, decision: str) -> None:
    """AI'ning firibgarlik/chek belgisi bilan moderator/haqiqiy hodisaning
    (tasdiqlash/rad etish/keyinchalik shikoyat) rozi/norozi bo'lishini
    yozib boradi - shu orqali AI qanchalik ANIQ ishlayotgani vaqt o'tishi
    bilan HAQIQIY raqamlarga asoslanib o'lchanadi (taxmin emas)."""
    conn = db()
    conn.execute(
        "INSERT INTO ai_feedback_log (listing_id, was_flagged, moderator_decision, created_at) VALUES (?, ?, ?, ?)",
        (listing_id, 1 if was_flagged else 0, decision, now_str()),
    )
    conn.commit()
    conn.close()


def ai_accuracy_summary(days: int = 7) -> dict:
    """So'nggi N kunda AI qanchalik aniq ishlaganini o'lchaydi:
    - flagged_total: AI shubhali/nomuvofiq deb belgilagan holatlar soni
    - flagged_but_approved: AI belgilagan-u, baribir moderator tasdiqlagan
      (AI noto'g'ri signal bergan bo'lishi mumkin - "yolg'on signal")
    - reported_after_unflagged: AI shubha bildirmagan, lekin keyinchalik
      foydalanuvchilar shikoyat qilgan (AI o'tkazib yuborgan bo'lishi
      mumkin - "o'tkazib yuborilgan holat")."""
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    flagged_total = conn.execute(
        "SELECT COUNT(*) c FROM ai_feedback_log WHERE was_flagged=1 AND created_at >= ?", (since,)
    ).fetchone()["c"]
    flagged_but_approved = conn.execute(
        "SELECT COUNT(*) c FROM ai_feedback_log WHERE was_flagged=1 AND moderator_decision='approved' AND created_at >= ?",
        (since,),
    ).fetchone()["c"]
    reported_after_unflagged = conn.execute(
        "SELECT COUNT(*) c FROM ai_feedback_log WHERE moderator_decision='reported_after_unflagged' AND created_at >= ?",
        (since,),
    ).fetchone()["c"]
    conn.close()
    return {
        "flagged_total": flagged_total,
        "flagged_but_approved": flagged_but_approved,
        "reported_after_unflagged": reported_after_unflagged,
    }


def get_usd_rate_history(days: int = 90) -> list:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    rows = conn.execute(
        "SELECT rate, recorded_at FROM usd_rate_history WHERE recorded_at >= ? ORDER BY recorded_at ASC", (since,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_district_price_history(district: str = None, days: int = 90) -> list:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    if district:
        rows = conn.execute(
            """SELECT district, avg_price_som, listing_count, recorded_at FROM district_price_history
               WHERE district = ? AND recorded_at >= ? ORDER BY recorded_at ASC""",
            (district, since),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT district, avg_price_som, listing_count, recorded_at FROM district_price_history
               WHERE recorded_at >= ? ORDER BY recorded_at ASC""",
            (since,),
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def has_prior_rejected_listing(user_id: int = None, phone: str = None) -> bool:
    """Foydalanuvchining (yoki - veb orqali anonim yuborilgan e'lonlar
    uchun, ular hammasi user_id=0 bilan saqlanadi, shuning uchun TELEFON
    RAQAMI bo'yicha) ilgari rad etilgan e'loni bo'lganmi - AI orqali
    avtomatik tasdiqlash (auto-moderation) uchun ishonch tekshiruvi: agar
    bo'lsa, bunday yuboruvchining KEYINGI e'loni ham AVTOMATIK emas, odam
    tomonidan ko'rib chiqiladi."""
    conn = db()
    if user_id:
        row = conn.execute("SELECT 1 FROM listings WHERE user_id = ? AND status = 'rejected' LIMIT 1", (user_id,)).fetchone()
    elif phone:
        row = conn.execute("SELECT 1 FROM listings WHERE telefon = ? AND status = 'rejected' LIMIT 1", (phone,)).fetchone()
    else:
        row = None
    conn.close()
    return row is not None


# ============================= SEVIMLILAR (bot va sayt UMUMIY) =============================

def toggle_favorite(user_id: int, listing_id: int) -> bool:
    """E'lonni sevimlilarga qo'shadi/o'chiradi - YANGI holatni (True=qo'shildi,
    False=o'chirildi) qaytaradi."""
    conn = db()
    row = conn.execute("SELECT id FROM favorites WHERE user_id = ? AND listing_id = ?", (user_id, listing_id)).fetchone()
    if row:
        conn.execute("DELETE FROM favorites WHERE id = ?", (row["id"],))
        conn.commit()
        conn.close()
        return False
    conn.execute("INSERT INTO favorites (user_id, listing_id, created_at) VALUES (?, ?, ?)", (user_id, listing_id, now_str()))
    conn.commit()
    conn.close()
    return True


def get_favorite_listing_ids(user_id: int) -> set:
    conn = db()
    rows = conn.execute("SELECT listing_id FROM favorites WHERE user_id = ?", (user_id,)).fetchall()
    conn.close()
    return {r["listing_id"] for r in rows}


def get_favorite_listings_full(user_id: int) -> list:
    """Foydalanuvchining sevimli e'lonlarini (hali FAOL/tasdiqlangan
    bo'lganlarini, eng yangisi birinchi) to'liq ma'lumot bilan qaytaradi.
    `photos` ustuni bazada JSON MATN sifatida saqlanadi - kartochka
    render qilinishi uchun bu yerda ro'yxatga PARSE qilib beriladi
    (boshqa joylarda - masalan web/listings_data.py'da - xuddi shunday)."""
    conn = db()
    rows = conn.execute(
        """SELECT l.* FROM favorites f JOIN listings l ON l.id = f.listing_id
           WHERE f.user_id = ? AND l.status = 'approved' AND COALESCE(l.expired,0) = 0
           ORDER BY f.created_at DESC""",
        (user_id,),
    ).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        try:
            d["photos"] = json.loads(d.get("photos") or "[]")
        except (TypeError, ValueError):
            d["photos"] = []
        result.append(d)
    return result


# ============================= E'LONNI TAHRIRLASH / YOPISH / O'CHIRISH (bot va sayt UMUMIY) =============================

LISTING_EDITABLE_FIELDS = ("manzil", "moljal", "kimlarga", "xona", "qulaylik", "narx")


def update_listing_fields(listing_id: int, updates: dict) -> None:
    """E'lonning ba'zi maydonlarini yangilaydi (FAQAT ruxsat etilgan
    maydonlar - telefon va rasmlar bu yerdan o'zgartirilmaydi). Narx
    o'zgarsa, `listing_price_history`ga eski/yangi qiymat yozib qo'yiladi -
    e'lon sahifasidagi "Narx tarixi" shundan o'qiladi."""
    updates = {k: v for k, v in updates.items() if k in LISTING_EDITABLE_FIELDS and v is not None}
    if not updates:
        return
    conn = db()
    if "narx" in updates:
        row = conn.execute("SELECT narx FROM listings WHERE id = ?", (listing_id,)).fetchone()
        old_narx = row["narx"] if row else None
        if old_narx is not None and old_narx != updates["narx"]:
            conn.execute(
                "INSERT INTO listing_price_history (listing_id, old_narx, new_narx, changed_at) VALUES (?, ?, ?, ?)",
                (listing_id, old_narx, updates["narx"], now_str()),
            )
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    conn.execute(f"UPDATE listings SET {set_clause} WHERE id = ?", (*updates.values(), listing_id))
    conn.commit()
    conn.close()


def get_price_history(listing_id: int) -> list:
    conn = db()
    rows = conn.execute(
        "SELECT * FROM listing_price_history WHERE listing_id = ? ORDER BY changed_at ASC", (listing_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def delete_listing_row(listing_id: int) -> None:
    conn = db()
    conn.execute("DELETE FROM listings WHERE id = ?", (listing_id,))
    conn.commit()
    conn.close()


def mark_listing_expired(listing_id: int) -> None:
    """Foydalanuvchi o'zining e'lonini "topshirildi" deb belgilashi -
    (bot/db.py'da AVVAL shu yerda edi, endi web ham ishlatgani uchun
    umumiy joyga ko'chirildi; bot/db.py hozir buni faqat qayta eksport
    qiladi)."""
    conn = db()
    conn.execute("UPDATE listings SET expired = 1 WHERE id = ?", (listing_id,))
    conn.commit()
    conn.close()


# ============================= KO'RISH VAQTINI BRON QILISH (bot va sayt UMUMIY) =============================
# MUHIM: bu yerdagi funksiyalar faqat SO'ROVNI SAQLAYDI. Kimga ruxsat
# berish (Limit obunasi yoki bepul ko'rish bor-yo'qligi) - chaqiruvchi kod
# tomonidan, bu yerga yozishdan OLDIN, xuddi telefon ko'rsatishdagi BILAN
# AYNAN BIR XIL qoida bilan tekshiriladi (bot/menu.py:reveal_phone_core,
# web/pages.py'dagi is_web_subscribed tekshiruvi) - shu orqali bu funksiya
# to'lov devorini (paywall) aylanib o'tish yo'liga aylanib qolmaydi.

def create_viewing_request(listing_id: int, user_id: int, requested_time: str) -> int:
    conn = db()
    conn.execute(
        "INSERT INTO viewing_requests (listing_id, user_id, requested_time, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
        (listing_id, user_id, requested_time, now_str()),
    )
    conn.commit()
    req_id = conn.execute("SELECT last_insert_rowid() id").fetchone()["id"]
    conn.close()
    return req_id


def get_viewing_request(request_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM viewing_requests WHERE id = ?", (request_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def update_viewing_request_status(request_id: int, status: str) -> None:
    conn = db()
    conn.execute("UPDATE viewing_requests SET status = ? WHERE id = ?", (status, request_id))
    conn.commit()
    conn.close()


def count_viewing_requests_today(user_id: int) -> int:
    today = datetime.now().strftime("%Y-%m-%d")
    conn = db()
    n = conn.execute(
        "SELECT COUNT(*) c FROM viewing_requests WHERE user_id = ? AND substr(created_at,1,10) = ?", (user_id, today)
    ).fetchone()["c"]
    conn.close()
    return n


# ============================= "MENING SO'ROVLARIM" (kabinet - foydalanuvchi o'zi yuborgan so'rovlar) =============================

def get_sent_inquiries(user_id: int) -> list:
    conn = db()
    rows = conn.execute(
        """SELECT li.*, l.manzil AS listing_manzil FROM listing_inquiries li
           LEFT JOIN listings l ON l.id = li.listing_id
           WHERE li.sender_user_id = ? ORDER BY li.created_at DESC""",
        (user_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_sent_viewing_requests(user_id: int) -> list:
    conn = db()
    rows = conn.execute(
        """SELECT vr.*, l.manzil AS listing_manzil FROM viewing_requests vr
           LEFT JOIN listings l ON l.id = vr.listing_id
           WHERE vr.user_id = ? ORDER BY vr.created_at DESC""",
        (user_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ============================= QO'LLAB-QUVVATLASH SO'ROVLARI (foydalanuvchi -> admin) =============================

def create_support_request(user_id: int, username: str, full_name: str, message: str) -> int:
    conn = db()
    conn.execute(
        "INSERT INTO support_requests (user_id, username, full_name, message, status, created_at) VALUES (?, ?, ?, ?, 'yangi', ?)",
        (user_id, username, full_name, message, now_str()),
    )
    conn.commit()
    req_id = conn.execute("SELECT last_insert_rowid() id").fetchone()["id"]
    conn.close()
    return req_id


def get_user_support_requests(user_id: int) -> list:
    conn = db()
    rows = conn.execute(
        "SELECT * FROM support_requests WHERE user_id = ? ORDER BY created_at DESC", (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_pending_support_requests(limit: int = 50) -> list:
    conn = db()
    rows = conn.execute(
        "SELECT * FROM support_requests WHERE status = 'yangi' ORDER BY created_at ASC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def reply_support_request(request_id: int, reply: str) -> dict | None:
    """Javob yozadi va so'rovni 'javob berildi' deb belgilaydi - qaysi
    foydalanuvchiga bildirishnoma yuborish kerakligini bilish uchun
    to'liq qatorni (user_id bilan) qaytaradi."""
    conn = db()
    conn.execute(
        "UPDATE support_requests SET admin_reply = ?, status = 'javob_berildi', replied_at = ? WHERE id = ?",
        (reply, now_str(), request_id),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM support_requests WHERE id = ?", (request_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


# ============================= BILDIRISHNOMALAR (admin -> foydalanuvchi, shaxsiy kabinetda ko'rinadi) =============================

def add_user_notification(user_id: int, title: str, body: str) -> None:
    conn = db()
    conn.execute(
        "INSERT INTO user_notifications (user_id, title, body, is_read, created_at) VALUES (?, ?, ?, 0, ?)",
        (user_id, title, body, now_str()),
    )
    conn.commit()
    conn.close()


def broadcast_notification(title: str, body: str) -> int:
    """Barcha (botdan foydalangan) foydalanuvchilarga bitta xabarni
    yuboradi - nechta odamga yetganini qaytaradi."""
    conn = db()
    user_ids = [r["user_id"] for r in conn.execute("SELECT user_id FROM users").fetchall()]
    now = now_str()
    conn.executemany(
        "INSERT INTO user_notifications (user_id, title, body, is_read, created_at) VALUES (?, ?, ?, 0, ?)",
        [(uid, title, body, now) for uid in user_ids],
    )
    conn.commit()
    conn.close()
    return len(user_ids)


def get_user_notifications(user_id: int, limit: int = 20) -> list:
    conn = db()
    rows = conn.execute(
        "SELECT * FROM user_notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT ?", (user_id, limit)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def count_unread_notifications(user_id: int) -> int:
    conn = db()
    n = conn.execute("SELECT COUNT(*) c FROM user_notifications WHERE user_id = ? AND is_read = 0", (user_id,)).fetchone()["c"]
    conn.close()
    return n


def mark_notifications_read(user_id: int) -> None:
    conn = db()
    conn.execute("UPDATE user_notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0", (user_id,))
    conn.commit()
    conn.close()
