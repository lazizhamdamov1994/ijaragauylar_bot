"""Xodim rollari: nomlar va huquqlar bir joyda."""
from __future__ import annotations

ROLE_LABELS = {
    "director": "Rahbar",
    "admin": "Admin",
    "moderator": "Moderator",
    "agent": "Agent (rieltor)",
}

ROLE_HELP = {
    "director": "Hamma narsa: topshiriq beradi, barcha KPI va hisobotlarni ko'radi, sozlamalar.",
    "admin": "Admin panel to'liq: sozlamalar, xodimlar, API, e'lonlar, lidlar.",
    "moderator": "E'lonlarni tasdiqlaydi, lidlar bilan ishlaydi. Sozlamalar va xodimlarga kira olmaydi.",
    "agent": "Botda e'lon qo'shadi, o'z lidlari va topshiriqlari bilan ishlaydi, shaxsiy KPI.",
}

# Bot orqali ulanadigan chat turlari (sozlama kaliti, nomi)
CHAT_SLOTS = [
    ("admin_chat_id", "👥 Admin guruhi", "Umumiy ogohlantirishlar (disk, server, xatolar)"),
    ("moderation_chat_id", "🛡 Moderatsiya guruhi", "Agent e'lonlarini tasdiqlash"),
    ("leads_chat_id", "🔥 Lidlar guruhi", "Yangi mijoz murojaatlari va javob muddati ogohlantirishlari"),
    ("reports_chat_id", "📊 Hisobot guruhi", "Rahbar uchun kunlik va haftalik KPI hisobotlari"),
    ("channel_id", "📢 Sotuv kanali", "Sotuvdagi uylar e'lonlari"),
    ("channel_rent_id", "🔑 Ijara kanali", "Ijaradagi uylar e'lonlari (bo'sh bo'lsa sotuv kanaliga)"),
]
CHAT_SLOT_LABELS = {k: label for k, label, _ in CHAT_SLOTS}
