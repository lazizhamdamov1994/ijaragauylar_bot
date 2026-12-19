"""
E'lonlarni bazadan o'qish va narx/karta sozlamalari - saytning barcha
sahifalari shu yerdagi funksiyalardan foydalanadi.
"""
import asyncio
import json as _json
import logging
import os
import re
from datetime import datetime, timedelta

import httpx

from common.config import BOT_TOKEN, BOT_USERNAME, CARD_NUMBER, CHANNEL_ID, CHANNEL_USERNAME
from common.db import db, get_setting, now_str
from common.districts import (
    TASHKENT_DISTRICTS,
    current_usd_to_som_rate,
    format_price_compact,
    format_price_dual,
    get_aliases_for_district,
    parse_price_value,
)
from web.render import RENTAL_TYPE_LABELS, photo_url
from bot.helpers import build_caption, channel_keyboard

logger = logging.getLogger(__name__)

def current_subscription_price() -> int:
    try:
        return int(get_setting("subscription_price", os.getenv("SUBSCRIPTION_PRICE", "20000")))
    except (TypeError, ValueError):
        return 20000


def current_subscription_days() -> int:
    try:
        return int(get_setting("subscription_days", os.getenv("SUBSCRIPTION_DAYS", "30")))
    except (TypeError, ValueError):
        return 30



def _apply_dual_price(d: dict, usd_rate: int) -> dict:
    """Narxni saytda ko'rsatishga tayyorlaydi: asl narxni ixcham qiladi
    (`narx`) va admin kursiga ko'ra ikkinchi valyutadagi taxminiy qiymatni
    qo'shadi (`narx_approx`) - shu orqali dollarda va so'mda kiritilgan
    e'lonlar bir-biriga solishtirib ko'rinadi (masalan "300 $" yonida
    "≈ 3 810 000 so'm")."""
    main, approx = format_price_dual(d.get("narx"), usd_rate)
    d["narx"] = main
    d["narx_approx"] = approx
    return d


def get_active_listings():
    conn = db()
    rows = conn.execute(
        """SELECT id, manzil, moljal, kimlarga, xona, narx, latitude, longitude, created_at,
                  channel_msg_id, price_charged, category, photos
           FROM listings
           WHERE status = 'approved' AND COALESCE(expired,0) = 0
           AND COALESCE(source,'bot') != 'student_group'
           AND latitude IS NOT NULL AND longitude IS NOT NULL
           ORDER BY (CASE WHEN COALESCE(price_charged,0) > 0 THEN 0 ELSE 1 END) ASC, created_at DESC"""
    ).fetchall()
    conn.close()
    usd_rate = current_usd_to_som_rate()
    result = []
    for r in rows:
        d = dict(r)
        if d.get("channel_msg_id") and CHANNEL_USERNAME:
            d["post_link"] = f"https://t.me/{CHANNEL_USERNAME}/{d['channel_msg_id']}"
        else:
            d["post_link"] = None
        try:
            photos = _json.loads(d.pop("photos") or "[]")
        except Exception:
            photos = []
        d["photo"] = photo_url(photos[0]) if photos else ""
        d["is_paid"] = bool((d.get("price_charged") or 0) > 0)
        d["detail_link"] = f"/uy/{d['id']}"
        _apply_dual_price(d, usd_rate)
        result.append(d)
    return result


# ============================= OMMAVIY SAYT - MA'LUMOTLAR =============================

PER_PAGE = 12


def _parse_photos(row_dict):
    try:
        row_dict["photos"] = _json.loads(row_dict.get("photos") or "[]")
    except Exception:
        row_dict["photos"] = []
    return row_dict


def get_site_listings(hudud: str = "", xona: str = "", page: int = 1, rental_type: str = "", sort: str = ""):
    conn = db()
    query = "SELECT * FROM listings WHERE status='approved' AND COALESCE(expired,0)=0 AND COALESCE(source,'bot') != 'student_group'"
    params = []
    if hudud:
        # MUHIM: tuman tanlansa, faqat aynan shu nom EMAS, balki unga
        # bog'langan barcha kalit so'zlar (masalan "Darxon" -> Sergeli)
        # ham qidiriladi - shu orqali mahalla/mavze nomi bilan yozilgan
        # e'lonlar ham tegishli tuman filtrida chiqadi.
        keywords = get_aliases_for_district(hudud) if hudud in TASHKENT_DISTRICTS else [hudud]
        or_clauses = []
        for kw in keywords:
            or_clauses.append("manzil LIKE ?")
            params.append(f"%{kw}%")
            or_clauses.append("moljal LIKE ?")
            params.append(f"%{kw}%")
        query += " AND (" + " OR ".join(or_clauses) + ")"
    if xona:
        query += " AND xona LIKE ?"
        params.append(f"%{xona}%")
    if rental_type and rental_type in RENTAL_TYPE_LABELS:
        query += " AND COALESCE(rental_type,'uzoq_muddat') = ?"
        params.append(rental_type)
    if sort in ("yangi", "arzon", "qimmat"):
        # "Eng yangi"/"Eng arzon"/"Eng qimmat" - foydalanuvchi ANIQ shu
        # mezon bo'yicha tartiblanishini kutadi, shuning uchun "TOP"
        # pullik e'lonlarni yuqoriga surish (pinning) qo'llanilmaydi -
        # narx/vaqt bo'yicha saralash pastda (Python'da, narx uchun) yoki
        # shu yerda (vaqt uchun) to'g'ridan-to'g'ri qo'llanadi.
        query += " ORDER BY created_at DESC"
    else:
        # "Tanlangan" (standart) - pullik ("TOP") e'lonlar — egasi
        # «topshirildi» deb belgilamaguncha — ro'yxat boshida turadi
        # (botdagi kanalga qayta-joylash mantig'i bilan bir xil).
        query += " ORDER BY (CASE WHEN COALESCE(price_charged,0) > 0 THEN 0 ELSE 1 END) ASC, created_at DESC"
    rows = conn.execute(query, params).fetchall()
    conn.close()
    listings = [_parse_photos(dict(r)) for r in rows]

    # MUHIM: narx qiymati (saralash uchun) va ko'rsatiladigan ikkinchi
    # valyutadagi taxminiy narx (`narx_approx`) BITTA joriy admin kursidan
    # hisoblanadi - shu orqali dollarda va so'mda kiritilgan e'lonlar
    # to'g'ri solishtiriladi (masalan "Eng arzon" saralashda ham).
    usd_rate = current_usd_to_som_rate()
    for l in listings:
        l["_price_value"] = parse_price_value(l.get("narx"), usd_rate)
        _apply_dual_price(l, usd_rate)

    if sort in ("arzon", "qimmat"):
        reverse = sort == "qimmat"
        priced = [l for l in listings if l["_price_value"] is not None]
        unpriced = [l for l in listings if l["_price_value"] is None]
        priced.sort(key=lambda l: l["_price_value"], reverse=reverse)
        listings = priced + unpriced

    for l in listings:
        l.pop("_price_value", None)

    total = len(listings)
    start = (page - 1) * PER_PAGE
    return listings[start:start + PER_PAGE], total


def get_site_listing(listing_id: int):
    conn = db()
    row = conn.execute(
        "SELECT * FROM listings WHERE id = ? AND status='approved' AND COALESCE(expired,0)=0 "
        "AND COALESCE(source,'bot') != 'student_group'",
        (listing_id,),
    ).fetchone()
    conn.close()
    if not row:
        return None
    return _apply_dual_price(_parse_photos(dict(row)), current_usd_to_som_rate())


def get_related_listings(listing_id: int, hudud_hint: str, limit: int = 3):
    conn = db()
    rows = conn.execute(
        """SELECT id, manzil, moljal, xona, narx, photos, price_charged, rental_type, kimlarga, is_quick FROM listings
           WHERE status='approved' AND COALESCE(expired,0)=0 AND id != ?
           AND COALESCE(source,'bot') != 'student_group'
           AND (manzil LIKE ? OR moljal LIKE ?)
           ORDER BY (CASE WHEN COALESCE(price_charged,0) > 0 THEN 0 ELSE 1 END) ASC, created_at DESC LIMIT ?""",
        (listing_id, f"%{hudud_hint[:15]}%", f"%{hudud_hint[:15]}%", limit),
    ).fetchall()
    conn.close()
    usd_rate = current_usd_to_som_rate()
    return [_apply_dual_price(_parse_photos(dict(r)), usd_rate) for r in rows]


def site_stats_summary():
    conn = db()
    active = conn.execute(
        "SELECT COUNT(*) c FROM listings WHERE status='approved' AND COALESCE(expired,0)=0 "
        "AND COALESCE(source,'bot') != 'student_group'"
    ).fetchone()["c"]
    users = conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
    conn.close()
    return {"active": active, "users": users}


_channel_count_cache = {"value": None, "fetched_at": 0.0}


def channel_subscriber_count() -> int:
    """Telegram kanalidagi haqiqiy obunachilar soni - sayt tashrifchilariga
    ijtimoiy isbot (social proof) ko'rsatish uchun ("12 000+ obunachi").
    MUHIM: bu har bir sahifa yuklanishida Telegram API'ga so'rov yubormaydi -
    natija 30 daqiqa xotirada saqlanadi (keshlanadi), aks holda ko'p
    tashrifchi bo'lganda Telegram tomonidan cheklanib (rate limit) qolishi
    yoki sahifa yuklanishini sekinlashtirishi mumkin edi. API ishlamasa yoki
    sozlanmagan bo'lsa - jimgina 0 qaytaradi (banner sondan ko'rinmaydi)."""
    import time

    now = time.monotonic()
    if _channel_count_cache["value"] is not None and now - _channel_count_cache["fetched_at"] < 1800:
        return _channel_count_cache["value"]
    count = 0
    chat_id = CHANNEL_ID if CHANNEL_ID else (f"@{CHANNEL_USERNAME}" if CHANNEL_USERNAME else None)
    if BOT_TOKEN and chat_id:
        try:
            resp = httpx.get(
                f"https://api.telegram.org/bot{BOT_TOKEN}/getChatMemberCount",
                params={"chat_id": chat_id}, timeout=3,
            )
            data = resp.json()
            if data.get("ok"):
                count = int(data.get("result") or 0)
        except Exception:
            logger.warning("Telegram kanal obunachilar sonini olib bo'lmadi", exc_info=True)
    _channel_count_cache["value"] = count
    _channel_count_cache["fetched_at"] = now
    return count



def current_listing_price() -> int:
    try:
        return int(get_setting("listing_price", "20000"))
    except (TypeError, ValueError):
        return 20000


def current_card_number() -> str:
    return get_setting("card_number", CARD_NUMBER)


def normalize_phone_web(raw: str):
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("998") and len(digits) == 12:
        pass
    elif len(digits) == 9:
        digits = "998" + digits
    else:
        return None
    if not re.fullmatch(r"998\d{9}", digits):
        return None
    return "+" + digits


def web_submissions_today(ip: str) -> int:
    since = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db()
    n = conn.execute(
        "SELECT COUNT(*) c FROM web_listing_submissions WHERE ip = ? AND created_at >= ?", (ip, since)
    ).fetchone()["c"]
    conn.close()
    return n


def record_web_submission(ip: str) -> None:
    conn = db()
    conn.execute("INSERT INTO web_listing_submissions (ip, created_at) VALUES (?, ?)", (ip, now_str()))
    conn.commit()
    conn.close()


async def post_listing_to_channel(listing: dict):
    """Kanalga rasmlar (va video bo'lsa - video ham) ALOHIDA captionsiz
    joylanadi, SO'NGRA caption+tugmalar BUTUNLAY alohida matn xabarida
    yuboriladi (bot/admin_moderation.py'dagi send_listing_to_channel BILAN
    BIR XIL dizayn, ATAYIN eski uslub - faqat bu yerda PTB Bot obyekti
    o'rniga xom httpx so'rovlari ishlatiladi, chunki web/ kontekstida
    tayyor Bot obyekti yo'q). Muvaffaqiyatli bo'lsa yuborilgan matn
    xabarining message_id'sini qaytaradi, aks holda None. web/api.py (admin
    qo'lda tasdiqlaganda) va web/pages.py (AI avtomatik tasdiqlaganda)
    IKKALASI HAM shu bitta funksiyani ishlatadi - mantiq ikki joyda
    takrorlanmaydi."""
    if not BOT_TOKEN or not CHANNEL_ID:
        return None
    photos = listing.get("photos") or []
    videos = listing.get("videos") or []
    caption = build_caption(listing, BOT_USERNAME)
    keyboard = channel_keyboard(listing["id"], BOT_USERNAME, listing.get("latitude"), listing.get("longitude"))

    async with httpx.AsyncClient(timeout=30) as client:
        if videos:
            try:
                await client.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/sendVideo",
                    json={"chat_id": CHANNEL_ID, "video": videos[0], "supports_streaming": True},
                )
            except Exception:
                logger.exception("Kanalga videoni yuborishda xatolik (listing_id=%s)", listing.get("id"))
        try:
            if len(photos) == 1:
                await client.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto", json={"chat_id": CHANNEL_ID, "photo": photos[0]})
            elif photos:
                await client.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/sendMediaGroup",
                    json={"chat_id": CHANNEL_ID, "media": [{"type": "photo", "media": p} for p in photos]},
                )
        except Exception:
            logger.exception("Kanalga rasm yuborishda xatolik (listing_id=%s)", listing.get("id"))
            return None
        try:
            resp = await client.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                json={"chat_id": CHANNEL_ID, "text": caption, "parse_mode": "HTML", "reply_markup": keyboard.to_dict()},
            )
            data = resp.json()
            if not data.get("ok"):
                logger.error("Kanalga matn yuborishda xatolik: %s", data)
                return None
            return data["result"]["message_id"]
        except Exception:
            logger.exception("Kanalga matn yuborishda xatolik (listing_id=%s)", listing.get("id"))
            return None



