"""
Botning o'z ma'lumotlar bazasi qatlami - e'lonlar, obunalar, foydalanuvchilar,
bloklangan raqamlar, statistika. `common/db.py`dagi UMUMIY (sayt bilan
baham ko'rilgan) funksiyalardan farqli o'laroq, bu yerdagilar FAQAT botga xos.
"""
import json
import re
from datetime import datetime, timedelta

from common.db import db, now_str, safe_parse_dt, get_setting, set_setting, is_subscribed, get_blocked_phone, is_phone_blocked

from bot.constants import *  # noqa: F401,F403

# ============================= MA'LUMOTLAR BAZASI =============================
# MUHIM: bazaga oid umumiy funksiyalar endi common/db.py'da BITTA joyda
# (bot.py va dashboard.py ikkalasi ham shundan foydalanadi - nomlar va
# xatti-harakat ATAYIN eskisi bilan bir xil qoldirilgan).

from common.db import (  # noqa: E402
    db,
    now_str,
    safe_parse_dt,
    get_setting,
    set_setting,
    is_subscribed,
    get_blocked_phone,
    is_phone_blocked,
    init_and_migrate,
    mark_listing_expired,
    update_listing_fields,
    get_price_history,
    delete_listing_row,
    log_ai_feedback,
    grant_bonus_subscription_days,
    user_bonus_views,
    grant_bonus_view,
    consume_bonus_view,
    is_group_post_subscribed,
    save_group_post_request,
    get_group_post_request,
    approve_group_post_request,
    reject_group_post_request,
)


def init_db() -> None:
    """Bazadagi barcha jadval/ustunlarni yaratadi va standart sozlamalarni
    urug'laydi - endi common/db.init_and_migrate() orqali (bot va sayt bitta
    sxemani baham ko'radi)."""
    init_and_migrate()


def listing_price() -> int:
    return int(get_setting("listing_price"))


def subscription_price() -> int:
    return int(get_setting("subscription_price"))


def subscription_days() -> int:
    return int(get_setting("subscription_days"))


def card_number() -> str:
    return get_setting("card_number")


def subscriber_discount_percent() -> int:
    return int(get_setting("subscriber_discount_percent"))


def free_views_enabled() -> bool:
    return get_setting("free_views_enabled") == "1"


def free_views_count() -> int:
    return int(get_setting("free_views_count"))


def upsert_user(user_id: int, username, full_name, phone=None, source: str = None) -> bool:
    """Foydalanuvchini yaratadi/yangilaydi. True qaytarsa - bu ENDI YARATILGAN
    (haqiqatan YANGI) foydalanuvchi degani. `source` faqat YANGI foydalanuvchi
    yaratilganda signup_source ustuniga yoziladi ('bot' yoki 'site')."""
    conn = db()
    row = conn.execute("SELECT phone FROM users WHERE user_id = ?", (user_id,)).fetchone()
    is_new = row is None
    if row is None:
        conn.execute(
            "INSERT INTO users (user_id, username, full_name, phone, created_at, signup_source) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, username, full_name, phone, now_str(), source or "bot"),
        )
    else:
        conn.execute(
            "UPDATE users SET username = ?, full_name = ?, phone = COALESCE(?, phone) WHERE user_id = ?",
            (username, full_name, phone, user_id),
        )
    conn.commit()
    conn.close()
    return is_new


def get_user(user_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def user_free_limit(user_id: int) -> int:
    return free_views_count() if free_views_enabled() else 0


def user_free_used(user_id: int) -> int:
    u = get_user(user_id) or {}
    return u.get("free_views_used") or 0


def consume_free_view(user_id: int) -> None:
    conn = db()
    conn.execute("UPDATE users SET free_views_used = COALESCE(free_views_used,0) + 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()


def save_listing(data: dict, price_charged: int) -> int:
    conn = db()
    cur = conn.execute(
        """INSERT INTO listings
            (user_id, username, full_name, sender_phone, manzil, moljal, kimlarga, xona,
             qulaylik, narx, telefon, photos, videos, payment_receipt, price_charged, status, created_at,
             latitude, longitude, rental_type)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)""",
        (
            data["user_id"], data.get("username"), data.get("full_name"), data.get("sender_phone"),
            data["manzil"], data["moljal"], data["kimlarga"], data["xona"], data["qulaylik"], data["narx"],
            data["telefon"], json.dumps(data["rasmlar"]), json.dumps(data.get("videolar") or []),
            data.get("payment_receipt"), price_charged, now_str(),
            data.get("latitude"), data.get("longitude"), data.get("rental_type") or "uzoq_muddat",
        ),
    )
    conn.commit()
    listing_id = cur.lastrowid
    conn.close()
    return listing_id


def minutes_since_last_listing(user_id: int):
    """Foydalanuvchining ENG SO'NGGI e'loni (statusidan qat'iy nazar)
    yuborilganidan buyon nechta daqiqa o'tganini qaytaradi - talabalar
    guruhiga spam/firibgarlik oqimining oldini olish uchun (15 daqiqalik
    "sovib ketish" davri). Hali umuman e'lon joylamagan bo'lsa - None."""
    conn = db()
    row = conn.execute(
        "SELECT created_at FROM listings WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,)
    ).fetchone()
    conn.close()
    if not row or not row["created_at"]:
        return None
    last = safe_parse_dt(row["created_at"])
    if last is None:
        return None
    return (datetime.now() - last).total_seconds() / 60


def save_quick_listing(user_id: int, username, full_name, telefon: str, manzil: str, narx: str, raw_text: str, rasmlar: list, xona: str = "", source: str = "bot") -> int:
    """Admin uchun tezkor rejim: OLX'dan ko'chirilgan matn HECH QANDAY o'zgartirishsiz,
    aynan o'zi saqlanadi va kanalga shu holicha (branding qo'shilmasdan) chiqadi.
    Manzil va narx endi MAJBURIY - shu ikkisi tufayli tezkor e'lonlar ham saytda
    aniq manzili va narxi bilan (lite shablonda) to'g'ri ko'rinadi. Xona (ixtiyoriy,
    odatda AI orqali matndan aniqlanadi) - saytdagi xonalar soni filtri uchun.
    `source` - talabalar guruhidan (bot/flow_student_group.py) kelgan e'lonlarni
    "student_group" deb belgilash uchun (web/listings_data.py bu e'lonlarni
    umumiy sayt bo'limlaridan chiqarib tashlaydi - alohida auditoriya)."""
    conn = db()
    cur = conn.execute(
        """INSERT INTO listings
            (user_id, username, full_name, manzil, moljal, kimlarga, xona, qulaylik, narx,
             telefon, photos, price_charged, status, is_quick, raw_text, created_at, source)
           VALUES (?, ?, ?, ?, '', '', ?, '', ?, ?, ?, 0, 'pending', 1, ?, ?, ?)""",
        (user_id, username, full_name, manzil, xona, narx, telefon, json.dumps(rasmlar), raw_text, now_str(), source),
    )
    conn.commit()
    listing_id = cur.lastrowid
    conn.close()
    return listing_id


def update_group_draft_listing(listing_id: int, manzil: str, narx: str, xona: str, telefon: str, raw_text: str, photos: list) -> None:
    """MUHIM: bu FAQAT talabalar guruhiga to'g'ridan-to'g'ri joylangan
    e'lonning sessiya davomida (ketma-ket kelgan xabarlar asosida)
    ICHKI qayta yangilanishi uchun - umumiy update_listing_fields()'dan
    FARQLI o'laroq, bu yerda telefon/photos ham yangilanadi (chunki
    sessiya hali tugamagan, foydalanuvchi hali yozishni davom ettirishi
    mumkin - bu "o'z e'lonini keyinroq tahrirlash" emas, "hali yozib
    bo'lmagan e'lonni to'ldirish")."""
    conn = db()
    conn.execute(
        "UPDATE listings SET manzil=?, narx=?, xona=?, telefon=?, raw_text=?, photos=? WHERE id=?",
        (manzil, narx, xona, telefon, raw_text, json.dumps(photos), listing_id),
    )
    conn.commit()
    conn.close()


def cleanup_stuck_group_listings(stale_minutes: int = 10) -> int:
    """Guruhga yozilayotgan e'lon SESSIYASI hali tugamasdan (odatda 90
    soniya) bot jarayoni to'xtab qolsa (masalan server qayta ishga
    tushganda) - on_student_group_message() darhol 'approved' qilib
    qo'ygan draft (yakuniy manzil tekshiruvi hali o'tmagan,
    "Aniqlanmagan" holida) saytda ABADIY osilib qolardi, chunki yakuniy
    tekshiruv/rad etish faqat xotiradagi (restart'da yo'qoladigan)
    job_queue vaqt-ichidagi hodisa orqali amalga oshadi. Shuning uchun
    bot HAR ISHGA TUSHGANDA shunday "yetim" qolgan yozuvlarni tozalaydi.
    stale_minutes - haqiqiy sessiya oynasi (SESSION_WINDOW_SECONDS=90
    soniya)dan ancha uzoqroq, hali yozilayotgan haqiqiy sessiyani
    adashtirib yubormaslik uchun. Qaytaradi: tozalangan yozuvlar soni."""
    threshold = (datetime.now() - timedelta(minutes=stale_minutes)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    rows = conn.execute(
        "SELECT id FROM listings WHERE (source = 'student_group' OR is_quick = 1) AND status = 'approved' AND manzil = 'Aniqlanmagan' AND created_at < ?",
        (threshold,),
    ).fetchall()
    conn.close()
    for row in rows:
        delete_listing_row(row["id"])
    return len(rows)


def backfill_student_group_source() -> int:
    """`source='student_group'` ustuni (va uni save_quick_listing()'ga
    qo'shish) kiritilishidan OLDIN yaratilgan guruh e'lonlari hali ham
    source='bot' (standart) holida qolgan - shuning uchun
    web/listings_data.py'ning yangi chiqarib tashlash filtridan "qochib"
    saytda ko'rinishda davom etadi. Buni ORQAGA QARAB tuzatish mumkin:
    is_quick=1 bo'lgan yozuvlarni FAQAT ikkita joy yaratadi -
    bot/flow_quick.py ("Tezkor e'lon", FAQAT admin/moderator kira oladi -
    quick_entry()dagi is_staff() tekshiruvi) va bot/flow_student_group.py
    (guruhdagi HAR QANDAY a'zoning oddiy xabaridan, avtomatik). Demak:
    is_quick=1 BO'LIB, egasi (user_id) na admin, na moderator bo'lsa -
    bu albatta guruhdan kelgan, chunki oddiy foydalanuvchi "Tezkor
    e'lon"ga kira olmaydi. Bot har ishga tushganda shu mantiq bilan eski
    yozuvlarni to'g'rilaydi (bir marta to'g'rilangandan keyin qayta-qayta
    chaqirish xavfsiz - allaqachon belgilanganlarni qayta tegmaydi)."""
    conn = db()
    staff_ids = set(ADMIN_IDS)
    staff_ids.update(r["user_id"] for r in conn.execute("SELECT user_id FROM extra_admins").fetchall())
    staff_ids.update(r["user_id"] for r in conn.execute("SELECT user_id FROM moderators").fetchall())
    rows = conn.execute(
        "SELECT id, user_id FROM listings WHERE is_quick = 1 AND COALESCE(source,'bot') != 'student_group'"
    ).fetchall()
    to_fix = [row["id"] for row in rows if row["user_id"] not in staff_ids]
    if to_fix:
        conn.executemany("UPDATE listings SET source = 'student_group' WHERE id = ?", [(i,) for i in to_fix])
        conn.commit()
    conn.close()
    return len(to_fix)


def get_listing(listing_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d["photos"] = json.loads(d["photos"] or "[]")
    try:
        d["videos"] = json.loads(d.get("videos") or "[]")
    except (TypeError, ValueError):
        d["videos"] = []
    return d


def update_listing_status(listing_id: int, status: str, reason=None, channel_msg_id=None) -> None:
    conn = db()
    conn.execute(
        "UPDATE listings SET status = ?, reject_reason = ?, channel_msg_id = COALESCE(?, channel_msg_id) WHERE id = ?",
        (status, reason, channel_msg_id, listing_id),
    )
    if status == "approved":
        conn.execute("UPDATE listings SET last_confirmed_at = ? WHERE id = ?", (now_str(), listing_id))
    conn.commit()
    conn.close()


def set_listing_receipt_warning(listing_id: int, warning: str) -> None:
    conn = db()
    conn.execute("UPDATE listings SET receipt_warning = ? WHERE id = ?", (warning, listing_id))
    conn.commit()
    conn.close()


def set_listing_scam_warning(listing_id: int, reason: str) -> None:
    conn = db()
    conn.execute("UPDATE listings SET ai_scam_warning = ? WHERE id = ?", (reason, listing_id))
    conn.commit()
    conn.close()


def set_subscription_receipt_warning(subscription_id: int, warning: str) -> None:
    conn = db()
    conn.execute("UPDATE subscriptions SET receipt_warning = ? WHERE id = ?", (warning, subscription_id))
    conn.commit()
    conn.close()



def confirm_listing_still_available(listing_id: int) -> None:
    conn = db()
    conn.execute("UPDATE listings SET last_confirmed_at = ? WHERE id = ?", (now_str(), listing_id))
    conn.commit()
    conn.close()


def get_stale_listings(days: int) -> list:
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    rows = conn.execute(
        "SELECT * FROM listings WHERE status = 'approved' AND expired = 0 AND last_confirmed_at <= ?",
        (cutoff,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def increment_stale_report(listing_id: int) -> int:
    conn = db()
    conn.execute("UPDATE listings SET stale_reports = COALESCE(stale_reports,0) + 1 WHERE id = ?", (listing_id,))
    conn.commit()
    row = conn.execute("SELECT stale_reports FROM listings WHERE id = ?", (listing_id,)).fetchone()
    conn.close()
    return row["stale_reports"] if row else 0


def has_user_reported(listing_id: int, user_id: int) -> bool:
    conn = db()
    row = conn.execute("SELECT 1 FROM listing_reports WHERE listing_id = ? AND user_id = ?", (listing_id, user_id)).fetchone()
    conn.close()
    return row is not None


def count_reports_for_listing(listing_id: int) -> int:
    """Bitta e'lon ustidan nechta ALOHIDA foydalanuvchi shikoyat qilgani
    (has_user_reported bitta userga bitta e'lon uchun bitta martadan
    ortiq yozishni oldini oladi - shuning uchun bu son allaqachon
    "nechta XIL odam" degani)."""
    conn = db()
    n = conn.execute("SELECT COUNT(*) c FROM listing_reports WHERE listing_id = ?", (listing_id,)).fetchone()["c"]
    conn.close()
    return n


def has_user_vouched(listing_id: int, user_id: int) -> bool:
    conn = db()
    row = conn.execute("SELECT 1 FROM listing_vouches WHERE listing_id = ? AND voter_user_id = ?", (listing_id, user_id)).fetchone()
    conn.close()
    return row is not None


def count_vouches_for_listing(listing_id: int) -> int:
    conn = db()
    n = conn.execute("SELECT COUNT(*) c FROM listing_vouches WHERE listing_id = ?", (listing_id,)).fetchone()["c"]
    conn.close()
    return n


def save_vouch(listing_id: int, voter_user_id: int) -> None:
    conn = db()
    conn.execute(
        "INSERT INTO listing_vouches (listing_id, voter_user_id, created_at) VALUES (?, ?, ?)",
        (listing_id, voter_user_id, now_str()),
    )
    conn.commit()
    conn.close()


def is_group_trusted_poster(user_id: int) -> bool:
    conn = db()
    row = conn.execute("SELECT 1 FROM group_trusted_posters WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return row is not None


def mark_group_trusted_poster(user_id: int, full_name, username, source_listing_id: int) -> None:
    conn = db()
    conn.execute(
        "INSERT OR REPLACE INTO group_trusted_posters (user_id, full_name, username, source_listing_id, trusted_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, full_name, username, source_listing_id, now_str()),
    )
    conn.commit()
    conn.close()


def list_group_trusted_posters(limit: int = 500) -> list:
    conn = db()
    rows = conn.execute(
        "SELECT * FROM group_trusted_posters ORDER BY trusted_at DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def count_user_reports_today(user_id: int) -> int:
    today = datetime.now().strftime("%Y-%m-%d")
    conn = db()
    n = conn.execute(
        "SELECT COUNT(*) c FROM listing_reports WHERE user_id = ? AND substr(created_at,1,10) = ?", (user_id, today)
    ).fetchone()["c"]
    conn.close()
    return n


def save_report(listing_id: int, user_id: int, reason: str) -> None:
    conn = db()
    conn.execute(
        "INSERT INTO listing_reports (listing_id, user_id, reason, created_at) VALUES (?, ?, ?, ?)",
        (listing_id, user_id, reason, now_str()),
    )
    row = conn.execute("SELECT ai_scam_warning FROM listings WHERE id = ?", (listing_id,)).fetchone()
    conn.commit()
    conn.close()
    # AI TAHLIL UCHUN: agar AI bu e'lonni joylashda shubhali deb
    # belgilamagan bo'lsa-yu, keyin foydalanuvchilar shikoyat qilsa - bu
    # AI'ning haqiqiy "o'tkazib yuborgan" holati bo'lishi mumkin (real
    # aniqlik o'lchovi uchun, common/ai.py'dagi ai_accuracy_summary).
    if row and not row["ai_scam_warning"]:
        log_ai_feedback(listing_id, was_flagged=False, decision="reported_after_unflagged")


def get_user_listings(user_id: int, limit: int = 10):
    conn = db()
    rows = conn.execute("SELECT * FROM listings WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_pending_listings(limit: int = 10):
    conn = db()
    rows = conn.execute("SELECT * FROM listings WHERE status = 'pending' ORDER BY id ASC LIMIT ?", (limit,)).fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        d["photos"] = json.loads(d["photos"] or "[]")
        result.append(d)
    return result


def count_pending_listings() -> int:
    conn = db()
    n = conn.execute("SELECT COUNT(*) c FROM listings WHERE status='pending'").fetchone()["c"]
    conn.close()
    return n


def get_pending_subscriptions(limit: int = 10):
    conn = db()
    rows = conn.execute("SELECT * FROM subscriptions WHERE status = 'pending' ORDER BY id ASC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def count_pending_subscriptions() -> int:
    conn = db()
    n = conn.execute("SELECT COUNT(*) c FROM subscriptions WHERE status='pending'").fetchone()["c"]
    conn.close()
    return n


def count_today_listings(user_id: int) -> int:
    today = datetime.now().strftime("%Y-%m-%d")
    conn = db()
    n = conn.execute(
        "SELECT COUNT(*) AS c FROM listings WHERE user_id = ? AND substr(created_at, 1, 10) = ?", (user_id, today)
    ).fetchone()["c"]
    conn.close()
    return n


def save_subscription_request(user_id: int, receipt_photo: str, price_charged: int, target_listing_id) -> int:
    conn = db()
    cur = conn.execute(
        "INSERT INTO subscriptions (user_id, receipt_photo, months, price_charged, target_listing_id, status, created_at) "
        "VALUES (?, ?, 1, ?, ?, 'pending', ?)",
        (user_id, receipt_photo, price_charged, target_listing_id, now_str()),
    )
    conn.commit()
    sub_id = cur.lastrowid
    conn.close()
    return sub_id


def get_subscription(sub_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM subscriptions WHERE id = ?", (sub_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def approve_subscription(sub_id: int):
    sub = get_subscription(sub_id)
    months = sub["months"] or 1
    expire_at = (datetime.now() + timedelta(days=subscription_days() * months)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    conn.execute(
        "UPDATE subscriptions SET status = 'approved', approved_at = ?, expire_at = ? WHERE id = ?",
        (now_str(), expire_at, sub_id),
    )
    conn.execute(
        "UPDATE subscriptions SET status='rejected', reject_reason='Avtomatik: boshqa so''rovingiz allaqachon tasdiqlandi' "
        "WHERE user_id = ? AND status = 'pending' AND id != ?",
        (sub["user_id"], sub_id),
    )
    conn.commit()
    conn.close()
    return sub["user_id"], expire_at


def reject_subscription(sub_id: int, reason: str) -> None:
    conn = db()
    conn.execute("UPDATE subscriptions SET status = 'rejected', reject_reason = ? WHERE id = ?", (reason, sub_id))
    conn.commit()
    conn.close()


def cancel_subscription(sub_id: int):
    sub = get_subscription(sub_id)
    if not sub:
        return None
    conn = db()
    conn.execute("UPDATE subscriptions SET status = 'cancelled' WHERE id = ?", (sub_id,))
    conn.commit()
    conn.close()
    return sub["user_id"]


# is_subscribed() endi common/db.py'dan import qilinadi (yuqoridagi import bloki).


def get_active_subscription_id(user_id: int):
    conn = db()
    row = conn.execute(
        "SELECT id, expire_at FROM subscriptions WHERE user_id = ? AND status = 'approved' ORDER BY expire_at DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    conn.close()
    if not row or not row["expire_at"]:
        return None
    parsed = safe_parse_dt(row["expire_at"])
    if parsed is None or parsed <= datetime.now():
        return None
    return row["id"]


def count_active_subscribers() -> int:
    conn = db()
    n = conn.execute("SELECT COUNT(*) c FROM subscriptions WHERE status='approved' AND expire_at > ?", (now_str(),)).fetchone()["c"]
    conn.close()
    return n


def active_subscribers_page(offset: int, limit: int = PAGE_SIZE):
    conn = db()
    rows = conn.execute(
        """SELECT s.id AS sub_id, s.user_id, s.expire_at, s.months, u.username, u.full_name, u.phone
           FROM subscriptions s LEFT JOIN users u ON u.user_id = s.user_id
           WHERE s.status = 'approved' AND s.expire_at > ?
           ORDER BY s.expire_at ASC LIMIT ? OFFSET ?""",
        (now_str(), limit, offset),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def stats_for_period(date_from: str, date_to_exclusive: str) -> dict:
    conn = db()

    def count(query, *params):
        return conn.execute(query, params).fetchone()["c"]

    listings_total = count("SELECT COUNT(*) c FROM listings WHERE created_at >= ? AND created_at < ?", date_from, date_to_exclusive)
    listings_approved = count("SELECT COUNT(*) c FROM listings WHERE created_at >= ? AND created_at < ? AND status='approved'", date_from, date_to_exclusive)
    listings_rejected = count("SELECT COUNT(*) c FROM listings WHERE created_at >= ? AND created_at < ? AND status='rejected'", date_from, date_to_exclusive)
    listings_pending = count("SELECT COUNT(*) c FROM listings WHERE created_at >= ? AND created_at < ? AND status='pending'", date_from, date_to_exclusive)
    listings_income = conn.execute(
        "SELECT COALESCE(SUM(price_charged),0) s FROM listings WHERE created_at >= ? AND created_at < ? AND status='approved'",
        (date_from, date_to_exclusive),
    ).fetchone()["s"]
    subs_total = count("SELECT COUNT(*) c FROM subscriptions WHERE created_at >= ? AND created_at < ?", date_from, date_to_exclusive)
    subs_approved = count("SELECT COUNT(*) c FROM subscriptions WHERE created_at >= ? AND created_at < ? AND status='approved'", date_from, date_to_exclusive)
    subs_income = conn.execute(
        "SELECT COALESCE(SUM(price_charged),0) s FROM subscriptions WHERE created_at >= ? AND created_at < ? AND status='approved'",
        (date_from, date_to_exclusive),
    ).fetchone()["s"]
    users_total = conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
    conn.close()
    return {
        "listings_total": listings_total, "listings_approved": listings_approved, "listings_rejected": listings_rejected,
        "listings_pending": listings_pending, "listings_income": listings_income, "subs_total": subs_total,
        "subs_approved": subs_approved, "subs_income": subs_income, "users_total": users_total,
    }


def stats_today() -> dict:
    today = datetime.now().strftime("%Y-%m-%d")
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    return stats_for_period(today, tomorrow)


def count_reports_received(user_id: int) -> int:
    conn = db()
    n = conn.execute(
        "SELECT COUNT(*) c FROM listing_reports WHERE listing_id IN (SELECT id FROM listings WHERE user_id = ?)", (user_id,)
    ).fetchone()["c"]
    conn.close()
    return n


def count_new_users_in_period(date_from: str, date_to_exclusive: str) -> int:
    conn = db()
    n = conn.execute(
        "SELECT COUNT(*) c FROM users WHERE created_at >= ? AND created_at < ?", (date_from, date_to_exclusive)
    ).fetchone()["c"]
    conn.close()
    return n




def normalize_phone(raw: str):
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("998") and len(digits) == 12:
        pass
    elif len(digits) == 9:
        digits = "998" + digits
    else:
        return None
    if not re.fullmatch(r"998\d{9}", digits):
        return None
    return "+" + digits


def block_phone(phone: str, reason: str, admin_id: int) -> None:
    conn = db()
    conn.execute(
        "INSERT OR REPLACE INTO blocked_phones (phone, reason, blocked_by, blocked_at) VALUES (?, ?, ?, ?)",
        (phone, reason, admin_id, now_str()),
    )
    conn.commit()
    conn.close()


def unblock_phone(phone: str) -> None:
    conn = db()
    conn.execute("DELETE FROM blocked_phones WHERE phone = ?", (phone,))
    conn.commit()
    conn.close()


def update_blocked_phone_reason(phone: str, reason: str) -> None:
    conn = db()
    conn.execute("UPDATE blocked_phones SET reason = ? WHERE phone = ?", (reason, phone))
    conn.commit()
    conn.close()


# get_blocked_phone() endi common/db.py'dan import qilinadi (yuqoridagi import bloki).


def count_blocked_phones() -> int:
    conn = db()
    n = conn.execute("SELECT COUNT(*) c FROM blocked_phones").fetchone()["c"]
    conn.close()
    return n


def has_recent_subscription_request(user_id: int, since: str) -> bool:
    conn = db()
    row = conn.execute("SELECT 1 FROM subscriptions WHERE user_id = ? AND created_at >= ? LIMIT 1", (user_id, since)).fetchone()
    conn.close()
    return row is not None


def list_blocked_phones_page(offset: int, limit: int = PAGE_SIZE):
    conn = db()
    rows = conn.execute(
        "SELECT * FROM blocked_phones ORDER BY blocked_at DESC LIMIT ? OFFSET ?", (limit, offset)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]



