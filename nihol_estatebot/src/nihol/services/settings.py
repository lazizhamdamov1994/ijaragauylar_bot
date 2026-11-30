"""Admin paneldan boshqariladigan sozlamalar.

Har bir sozlama shu yerda bir marta e'lon qilinadi (kalit, guruh, turi, standart qiymat).
Admin panel formasi shu ro'yxatdan avtomatik quriladi, kod esa `await cfg("kalit")` bilan o'qiydi.
Maxfiy qiymatlar (token, API kalit) bazada Fernet bilan shifrlangan holda saqlanadi.
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select

from nihol.cache import signal
from nihol.config import get_env
from nihol.db import session_scope
from nihol.models import Setting


@dataclass(frozen=True)
class Def:
    key: str
    group: str
    label: str
    type: str = "str"  # str | text | int | bool | list | times
    default: Any = ""
    secret: bool = False
    help: str = ""
    restart: str = ""  # o'zgarsa qayta ishga tushadigan servis: "bot"


TASHKENT_DISTRICTS = [
    "Bektemir", "Chilonzor", "Mirobod", "Mirzo Ulug'bek", "Olmazor", "Sergeli",
    "Shayxontohur", "Uchtepa", "Yakkasaroy", "Yangihayot", "Yashnobod", "Yunusobod",
]

DEFS: list[Def] = [
    # --- Ulanishlar ---
    Def("bot_token", "Ulanishlar", "Telegram bot token", secret=True,
        help="@BotFather dan olinadi. O'zgartirilsa bot avtomatik qayta ishga tushadi. "
             "Saqlagach «🔌 Ulanishlarni tekshirish» tugmasini bosing.", restart="bot"),
    Def("bot_username", "Ulanishlar", "Bot username",
        help="Masalan: nihola_estatebot. Bo'sh qolsa tekshirish paytida o'zi to'ldiriladi."),
    Def("channel_id", "Ulanishlar", "Sotuv kanali",
        help="@kanal_nomi yoki -100... ID. Bot kanalda admin bo'lishi shart. Eng oson: botni kanalga admin qiling — "
             "bot o'zi ID'ni yuborib «ulash» tugmasini beradi."),
    Def("channel_rent_id", "Ulanishlar", "Ijara kanali",
        help="Ijaradagi uylar shu kanalga chiqadi. Bo'sh bo'lsa — sotuv kanaliga."),
    Def("admin_chat_id", "Ulanishlar", "Admin guruhi",
        help="Umumiy ogohlantirishlar (disk, server, xatolar). Bo'sh bo'lsa — rahbar va adminlarga shaxsan."),
    Def("moderation_chat_id", "Ulanishlar", "Moderatsiya guruhi",
        help="Agent qo'shgan e'lonlar tasdiqlash uchun shu yerga keladi. Bo'sh bo'lsa — admin guruhiga."),
    Def("leads_chat_id", "Ulanishlar", "Lidlar guruhi",
        help="Yangi mijoz murojaatlari va javob muddati (SLA) ogohlantirishlari. Bo'sh bo'lsa — admin guruhiga."),
    Def("reports_chat_id", "Ulanishlar", "Hisobot guruhi (rahbar)",
        help="Kunlik va haftalik KPI hisobotlari. Bo'sh bo'lsa — admin guruhiga."),

    # --- Kompaniya / sayt ---
    Def("site_name", "Sayt", "Kompaniya nomi", default="Nihol Estate"),
    Def("site_tagline", "Sayt", "Shior", default="Toshkentda ishonchli uy-joy savdosi"),
    Def("contact_phone", "Sayt", "Telefon", default="+998 90 000 00 00"),
    Def("contact_address", "Sayt", "Ofis manzili", default="Toshkent"),
    Def("seo_description", "Sayt", "SEO tavsif", type="text",
        default="Toshkentda kvartira, hovli va yer uchastkalari sotuvi. Tekshirilgan e'lonlar, rieltor yordami."),
    Def("districts", "Sayt", "Tumanlar ro'yxati", type="list", default=TASHKENT_DISTRICTS),
    Def("usd_rate", "Sayt", "Dollar kursi (so'm)", type="int", default=12100,
        help="Narxni so'mda ham ko'rsatish uchun. 0 bo'lsa ko'rsatilmaydi."),

    # --- Kanal ---
    Def("channel_autopost", "Kanal", "Kanalga avtomatik post", type="bool", default=True),
    Def("post_times", "Kanal", "Post vaqtlari", type="times", default=["09:00", "13:00", "19:00"],
        help="Toshkent vaqti, vergul bilan: 09:00, 13:00, 19:00"),
    Def("posts_per_slot", "Kanal", "Har vaqtda nechta post", type="int", default=2),
    Def("repost_after_days", "Kanal", "Sotilmagan e'lonni necha kunda qayta chiqarish", type="int", default=7),
    Def("repost_max_times", "Kanal", "Maksimal qayta chiqarish soni", type="int", default=4),
    Def("quiet_days", "Kanal", "Post chiqmaydigan kunlar", type="list", default=[],
        help="Masalan: Yakshanba"),

    # --- Moderatsiya va CRM ---
    Def("require_moderation", "CRM", "Agent e'loni admin tasdig'idan o'tsin", type="bool", default=True),
    Def("lead_assign_mode", "CRM", "Lidlarni taqsimlash", default="owner",
        help="owner — e'lon egasi agentga; round_robin — navbat bilan; manual — admin o'zi"),
    Def("lead_sla_minutes", "CRM", "Lidga javob berish muddati (daqiqa)", type="int", default=15,
        help="Shu vaqtda bog'lanilmasa adminga ogohlantirish keladi."),
    Def("viewing_reminder_hours", "CRM", "Ko'rishdan necha soat oldin eslatma", type="int", default=2),

    Def("next_action_required", "CRM", "Har bir lidda «keyingi qadam» majburiy", type="bool", default=True,
        help="Lid «Bog'lanildi» bosqichiga o'tganda agentdan keyingi qadam va sanasini so'raydi; muddati o'tsa eslatadi."),
    Def("lost_reasons", "CRM", "Rad etish sabablari", type="list",
        default=["Narx qimmat", "Boshqa uy topdi", "Javob bermayapti", "Fikridan qaytdi", "Ipoteka/kredit chiqmadi",
                 "Joylashuv mos emas", "Boshqa"],
        help="Lid «Rad etildi» bo'lganda tanlanadi — tahlil bo'limida qaysi sabab ko'pligi ko'rinadi."),
    Def("stale_listing_days", "CRM", "E'lon necha kunda «uzoq turib qolgan» hisoblanadi", type="int", default=45,
        help="Shu muddatda sotilmagan va lid kam bo'lgan e'lonlar tahlilda narxni qayta ko'rib chiqish uchun belgilanadi."),

    # --- Topshiriqlar va hisobotlar ---
    Def("task_reminder_minutes", "Topshiriqlar", "Muddatdan necha daqiqa oldin eslatish", type="int", default=60),
    Def("daily_report", "Topshiriqlar", "Kunlik hisobot (hisobot guruhiga)", type="bool", default=True,
        help="Kun yakunida: yangi lidlar, ko'rsatuvlar, bitimlar, muddati o'tgan topshiriqlar, KPI reytingi."),
    Def("daily_report_time", "Topshiriqlar", "Kunlik hisobot vaqti", type="times", default=["19:00"]),

    # --- KPI vaznlari (jami 100 bo'lishi shart emas — nisbat bo'yicha hisoblanadi) ---
    Def("kpi_w_deals", "KPI", "Vazn: bitimlar", type="int", default=35, help="Oylik bitim rejasining bajarilishi"),
    Def("kpi_w_viewings", "KPI", "Vazn: ko'rsatuvlar", type="int", default=20, help="Oylik ko'rsatuv rejasining bajarilishi"),
    Def("kpi_w_leads", "KPI", "Vazn: lidlar bilan ishlash", type="int", default=10,
        help="Olingan lidlardan nechtasi bilan bog'lanilgani (foizda)"),
    Def("kpi_w_speed", "KPI", "Vazn: javob tezligi (SLA)", type="int", default=15,
        help="Lidga belgilangan daqiqa ichida bog'langanlar ulushi"),
    Def("kpi_w_tasks", "KPI", "Vazn: topshiriqlar intizomi", type="int", default=10,
        help="Muddati shu oyga to'g'ri kelgan topshiriqlardan o'z vaqtida bajarilganlari"),
    Def("kpi_w_listings", "KPI", "Vazn: yangi obyektlar", type="int", default=10,
        help="Agent jalb qilgan yangi e'lonlar (oylik reja bo'yicha)"),

    # --- Media ---
    Def("max_photos", "Media", "E'londagi maksimal rasm soni", type="int", default=12),
    Def("max_video_mb", "Media", "Video hajmi limiti (MB)", type="int", default=20,
        help="Telegram Bot API 20 MB dan katta faylni yuklab berolmaydi."),
    Def("max_video_sec", "Media", "Video davomiyligi limiti (soniya)", type="int", default=90),
    Def("watermark_text", "Media", "Watermark matni", default="nihol.uz"),
    Def("sold_media_keep_days", "Media", "Sotilgan e'lon medialarini saqlash (kun)", type="int", default=30,
        help="Muddat o'tgach faqat muqova rasmi qoladi."),
    Def("disk_alert_percent", "Media", "Disk ogohlantirish chegarasi (%)", type="int", default=85),

    # --- Server nazorati va zaxira ---
    Def("ram_alert_percent", "Server", "RAM ogohlantirish chegarasi (%)", type="int", default=90,
        help="Xotira shu foizdan oshsa admin guruhiga ogohlantirish keladi (6 soatda bir marta)."),
    Def("service_down_minutes", "Server", "Servis jim qolsa ogohlantirish (daqiqa)", type="int", default=10,
        help="Bot yoki sayt shu vaqt davomida «tirikman» demasa — ogohlantirish."),
    Def("backup_daily", "Server", "Har kuni avtomatik zaxira nusxa", type="bool", default=True,
        help="Baza data/backups/ papkasiga nusxalanadi, 14 kun saqlanadi. Serverdan tashqariga ham ko'chiring!"),
    Def("backup_time", "Server", "Zaxira vaqti", type="times", default=["03:15"]),
]

DEF_BY_KEY = {d.key: d for d in DEFS}
GROUPS = list(dict.fromkeys(d.group for d in DEFS))

_LOCAL_TTL = 10.0
_cache: dict[str, Any] = {}
_cache_at = 0.0


def _fernet() -> Fernet:
    key = hashlib.sha256(get_env().secret_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def parse_value(d: Def, raw: Any) -> Any:
    """Formadan kelgan qiymatni turiga moslab tekshiradi (xato bo'lsa ValueError)."""
    if d.type == "int":
        return int(str(raw).strip() or 0)
    if d.type == "bool":
        return str(raw).lower() in ("1", "true", "on", "yes", "ha")
    if d.type in ("list", "times"):
        if isinstance(raw, list):
            items = raw
        else:
            items = [x.strip() for x in str(raw).replace("\n", ",").split(",")]
        items = [x for x in items if x]
        if d.type == "times":
            for t in items:
                h, m = t.split(":")
                if not (0 <= int(h) < 24 and 0 <= int(m) < 60):
                    raise ValueError(t)
            items = sorted(f"{int(t.split(':')[0]):02d}:{int(t.split(':')[1]):02d}" for t in items)
        return items
    return str(raw).strip()


async def load_all(force: bool = False) -> dict[str, Any]:
    global _cache, _cache_at
    if not force and _cache and time.monotonic() - _cache_at < _LOCAL_TTL:
        return _cache
    values = {d.key: d.default for d in DEFS}
    async with session_scope() as s:
        for row in (await s.execute(select(Setting))).scalars():
            d = DEF_BY_KEY.get(row.key)
            if not d:
                continue
            try:
                raw = _fernet().decrypt(row.value.encode()).decode() if row.is_secret else row.value
                values[row.key] = json.loads(raw)
            except (InvalidToken, ValueError):
                continue
    env = get_env()
    if not values.get("bot_token") and env.bot_token:
        values["bot_token"] = env.bot_token
    _cache, _cache_at = values, time.monotonic()
    return values


async def cfg(key: str) -> Any:
    return (await load_all())[key]


async def save(changes: dict[str, Any]) -> list[str]:
    """Sozlamalarni saqlaydi. Qayta ishga tushirilishi kerak bo'lgan servislar ro'yxatini qaytaradi."""
    current = await load_all(force=True)
    restart: set[str] = set()
    async with session_scope() as s:
        for key, raw in changes.items():
            d = DEF_BY_KEY[key]
            if d.secret and (raw is None or raw == ""):
                continue  # bo'sh qoldirilgan maxfiy maydon = o'zgartirilmaydi
            value = parse_value(d, raw)
            if value == current.get(key):
                continue
            text = json.dumps(value, ensure_ascii=False)
            if d.secret:
                text = _fernet().encrypt(text.encode()).decode()
            await s.merge(Setting(key=key, value=text, is_secret=d.secret))
            if d.restart:
                restart.add(d.restart)
    await load_all(force=True)
    for svc in restart:
        await signal(f"restart:{svc}")
    return sorted(restart)


def mask(value: str) -> str:
    if not value:
        return ""
    return value[:4] + "•" * 8 + value[-4:] if len(value) > 10 else "•" * 8
