"""
Mini App (Telegram WebApp) sahifalari uchun qisqa muddatli, imzolangan
tokenlar - common/'da, chunki BOT tomonida yaratiladi (ruxsat berilgach),
WEB tomonida tekshiriladi (web/phone_miniapp.py) - ikkalasi ham shu bitta
funksiyalarni ishlatishi kerak (bot/ -> web/ import qilish TAQIQLANGAN).

Hozircha faqat "Uy egasi raqami" uchun ishlatiladi: bot/menu.py'dagi
reveal_phone_core() obuna/bepul ko'rish/bloklangan raqam/ban va h.k. - BARCHA
tekshiruvlarni o'tkazib, foydalanuvchiga raqamni ko'rsatishga QAROR
qilgandan KEYIN shu tokenni yaratadi. Bu ALOHIDA sessiya EMAS (web/auth.py
create_session_token()dan farqli, u butun kabinetga kirish huquqi beradi) -
faqat "ushbu foydalanuvchi ushbu e'lon raqamini bir necha daqiqa oldin
ko'rishga haqli deb topildi" degan imzolangan dalolatnoma. "phone." prefiksi -
boshqa turdagi tokenlar bilan ALMASHTIRILMASLIGI uchun soha ajratish
(domain separation).
"""
import base64
import hashlib
import hmac
import json
import time

from common.config import SESSION_SECRET


def create_phone_reveal_token(listing_id: int, user_id: int) -> str:
    payload = {"lid": int(listing_id), "uid": int(user_id), "iat": int(time.time())}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    b64 = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    sig = hmac.new(SESSION_SECRET.encode(), ("phone." + b64).encode(), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_phone_reveal_token(token: str, max_age_seconds: int = 900):
    """To'g'ri va eskirmagan bo'lsa - {'lid':..., 'uid':..., 'iat':...}
    qaytaradi, aks holda None."""
    try:
        b64, sig = token.rsplit(".", 1)
        expected = hmac.new(SESSION_SECRET.encode(), ("phone." + b64).encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        pad = "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(b64 + pad))
        if time.time() - payload.get("iat", 0) > max_age_seconds:
            return None
        return payload
    except Exception:
        return None
