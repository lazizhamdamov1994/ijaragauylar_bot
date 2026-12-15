"""
Fondagi rejalashtirilgan vazifalar (APScheduler orqali, PTB JobQueue).
"""
import asyncio
import difflib
import html
import io
import json
import logging
import os
import re
import sqlite3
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

from bot.constants import *  # noqa: F401,F403
from bot.db import *  # noqa: F401,F403
from bot.helpers import *  # noqa: F401,F403

logger = logging.getLogger(__name__)

# ============================= FONDAGI VAZIFALAR (JOBS) =============================

async def job_expiry_reminders(context: ContextTypes.DEFAULT_TYPE):
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    conn = db()
    rows = conn.execute("SELECT * FROM subscriptions WHERE status = 'approved' AND substr(expire_at, 1, 10) = ?", (tomorrow,)).fetchall()
    conn.close()
    for row in rows:
        try:
            await context.bot.send_message(
                row["user_id"],
                f"\u23f0 Limitingiz ertaga (<b>{row['expire_at'][:10]}</b>) tugaydi.\n\nUzluksiz foydalanish uchun hoziroq yangilang \U0001F447",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("\U0001F513 Limitni yangilash", callback_data="buy_subscription")]]),
            )
        except Exception:
            logger.exception("Eslatma yuborib bo'lmadi: user_id=%s", row["user_id"])


async def job_monthly_report(context: ContextTypes.DEFAULT_TYPE):
    now = datetime.now()
    first_of_this_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last_month_start = (first_of_this_month - timedelta(days=1)).replace(day=1)
    s = stats_for_period(last_month_start.strftime("%Y-%m-%d %H:%M:%S"), first_of_this_month.strftime("%Y-%m-%d %H:%M:%S"))
    period_label = last_month_start.strftime("%Y-%m")
    text = (
        f"\U0001F4C8 <b>Oylik hisobot \u2014 {period_label}</b>\n\n"
        f"\U0001F4DD Jami e'lonlar: {s['listings_total']} (\u2705 {s['listings_approved']} / \u274c {s['listings_rejected']})\n"
        f"\U0001F4B0 E'londan tushum: {s['listings_income']:,} so'm\n\n"
        f"\U0001F4B3 Obuna so'rovlari: {s['subs_total']} (\u2705 {s['subs_approved']})\n"
        f"\U0001F4B0 Obunadan tushum: {s['subs_income']:,} so'm\n\n"
        f"\U0001F4B5 Umumiy tushum: {s['listings_income'] + s['subs_income']:,} so'm\n"
        f"\U0001F465 Jami foydalanuvchilar: {s['users_total']}"
    )
    for admin_id in ADMIN_IDS:
        try:
            await context.bot.send_message(admin_id, text, parse_mode=ParseMode.HTML)
        except Exception:
            logger.exception("Oylik hisobotni yuborib bo'lmadi: admin_id=%s", admin_id)


BACKUP_DIR = "backups"
BACKUP_RETENTION_DAYS = 14
BACKUP_MAX_TELEGRAM_MB = 45


async def job_daily_backup(context: ContextTypes.DEFAULT_TYPE):
    """Har kuni bazaning IZCHIL (consistent) zaxira nusxasini oladi -
    xom faylni to'g'ridan-to'g'ri o'qish o'rniga sqlite3'ning o'z
    conn.backup() funksiyasidan foydalanadi: WAL rejimida xom faylning
    o'zi ba'zan hali diskka to'liq ko'chirilmagan so'nggi
    o'zgarishlarni o'tkazib yuborishi mumkin edi, backup() esa har doim
    TO'LIQ va izchil nusxa beradi. Oxirgi BACKUP_RETENTION_DAYS kunlik
    nusxa saqlanadi, eskilari o'chiriladi. Fayl BACKUP_MAX_TELEGRAM_MB
    dan katta bo'lsa, Telegram orqali yuborilmaydi (hajmi va Bot
    API'ning fayl yuborish chegarasiga yaqinlashishi sabab) - o'rniga
    adminga shunchaki hajmi va serverdagi joyi haqida ogohlantirish
    boradi, zaxiraning o'zi baribir serverda saqlanib qoladi."""
    if not os.path.exists(DB_PATH):
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    backup_path = os.path.join(BACKUP_DIR, f"zaxira_{today}.db")

    try:
        src = sqlite3.connect(DB_PATH)
        dst = sqlite3.connect(backup_path)
        with dst:
            src.backup(dst)
        dst.close()
        src.close()
    except Exception:
        logger.exception("Zaxira nusxa olishda xatolik")
        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    admin_id, "\u26a0\ufe0f Kunlik zaxira nusxa olishda XATOLIK yuz berdi \u2014 server loglarini tekshiring.",
                )
            except Exception:
                logger.exception("Adminga zaxira-xato ogohlantirishini yuborib bo'lmadi: admin_id=%s", admin_id)
        return

    try:
        cutoff = datetime.now() - timedelta(days=BACKUP_RETENTION_DAYS)
        for fname in os.listdir(BACKUP_DIR):
            if not (fname.startswith("zaxira_") and fname.endswith(".db")):
                continue
            fpath = os.path.join(BACKUP_DIR, fname)
            if datetime.fromtimestamp(os.path.getmtime(fpath)) < cutoff:
                os.remove(fpath)
    except Exception:
        logger.exception("Eski zaxira nusxalarni tozalashda xatolik")

    size_mb = os.path.getsize(backup_path) / (1024 * 1024)
    if size_mb > BACKUP_MAX_TELEGRAM_MB:
        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    admin_id,
                    f"\U0001F4BE Kunlik zaxira nusxa olindi ({today}, {size_mb:.1f} MB) \u2014 "
                    f"fayl Telegram orqali yuborish uchun juda katta, serverda <code>{backup_path}</code> "
                    f"manzilida saqlandi.",
                    parse_mode=ParseMode.HTML,
                )
            except Exception:
                logger.exception("Adminga zaxira-hajmi ogohlantirishini yuborib bo'lmadi: admin_id=%s", admin_id)
        return

    for admin_id in ADMIN_IDS:
        try:
            with open(backup_path, "rb") as f:
                await context.bot.send_document(
                    admin_id, document=f, filename=f"zaxira_{today}.db",
                    caption=f"\U0001F4BE Kunlik avtomatik zaxira nusxa \u2014 {today}",
                )
        except Exception:
            logger.exception("Zaxira nusxani yuborib bo'lmadi: admin_id=%s", admin_id)


async def job_morning_digest(context: ContextTypes.DEFAULT_TYPE):
    """Har kuni ertalab, agar kutayotgan ish bo'lsa, xodimlarga (admin+moderator) eslatadi."""
    pending_l = count_pending_listings()
    pending_s = count_pending_subscriptions()
    if pending_l == 0 and pending_s == 0:
        return
    text = (
        f"\u2600\ufe0f <b>Xayrli tong!</b>\n\n"
        f"\U0001F553 Kutayotgan ishlar bor:\n"
        f"\u2022 {pending_l} ta e'lon\n"
        f"\u2022 {pending_s} ta obuna so'rovi\n\n"
        f"\u00abKutayotganlar\u00bb tugmasi orqali ko'rib chiqing."
    )
    for staff_id in all_staff_ids():
        try:
            await context.bot.send_message(staff_id, text, parse_mode=ParseMode.HTML)
        except Exception:
            logger.exception("Ertalabki eslatmani yuborib bo'lmadi: user_id=%s", staff_id)



