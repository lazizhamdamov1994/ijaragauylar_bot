"""
Autentifikatsiya - ADMIN PANEL uchun oddiy parol (HTTP Basic) va veb-sayt
foydalanuvchilari uchun Telegram Login Widget HAMDA Google ("Sign in with
Google") orqali kirish (shaxsiy kabinet) - ikkalasi ham BIR XIL sessiya
tokeniga (create_session_token) tushadi, shuning uchun kabinet/paywall
kodi foydalanuvchi qaysi usul bilan kirganiga qarab farq qilmaydi.
"""
import base64
import hashlib
import hmac
import secrets
import time
import urllib.parse
from collections import defaultdict

import httpx
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

import json as _json

from common.config import BOT_TOKEN, DASH_PASS, DASH_USER, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, SESSION_COOKIE, SESSION_MAX_AGE, SESSION_SECRET
from common.db import is_subscribed

# MUHIM: bot/'dan import (boshqa web/ fayllaridagi bilan bir xil, izohi
# o'sha yerda) - admin ro'yxati BITTA joyda (bot/helpers.py: is_admin())
# qolishi uchun.
from bot.helpers import is_admin

# MUHIM: auto_error=False - shunsiz FastAPI Authorization sarlavhasi
# bo'lmagan so'rovni (masalan Telegram Mini App ichidan, cookie orqali
# keladigan so'rov) check_auth() ichiga YETIB BORMASDAN avtomatik 401 bilan
# rad etardi. Endi Basic sarlavha bo'lmasa `credentials` shunchaki None
# bo'ladi, check_auth() esa pastda admin Mini App cookie'sini tekshiradi -
# oddiy brauzer orqali Basic auth bilan kirish ESKICHA, o'zgarishsiz ishlaydi.
security = HTTPBasic(auto_error=False)

_failed_attempts: dict = defaultdict(list)
MAX_LOGIN_ATTEMPTS = 5
BLOCK_SECONDS = 900

# "Admin Mini App" sessiyasi - oddiy foydalanuvchi SESSION_COOKIE'dan
# ATAYLAB ALOHIDA (boshqa cookie nomi + boshqa imzo namespace'i, "admin."
# prefiksi) - admin BO'LMAGAN foydalanuvchining oddiy kabinet sessiyasi
# hech qachon admin panelga kirish huquqi bermasligi uchun.
ADMIN_SESSION_COOKIE = "tg_admin_session"
ADMIN_SESSION_MAX_AGE = 12 * 3600  # 12 soat - oddiy foydalanuvchi sessiyasidan QISQAROQ (xavfsizlik).


def create_admin_session_token(admin_uid: int) -> str:
    payload = {"uid": int(admin_uid), "iat": int(time.time())}
    raw = _json.dumps(payload, separators=(",", ":")).encode()
    b64 = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    sig = hmac.new(SESSION_SECRET.encode(), ("admin." + b64).encode(), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_admin_session_token(token: str):
    try:
        b64, sig = token.rsplit(".", 1)
        expected = hmac.new(SESSION_SECRET.encode(), ("admin." + b64).encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        pad = "=" * (-len(b64) % 4)
        payload = _json.loads(base64.urlsafe_b64decode(b64 + pad))
        if time.time() - payload.get("iat", 0) > ADMIN_SESSION_MAX_AGE:
            return None
        return payload
    except Exception:
        return None


def get_current_admin_webapp_user(request: Request):
    """Telegram Mini App orqali (initData tasdiqlangandan keyin) o'rnatilgan
    admin cookie'sini tekshiradi. is_admin() HAR DOIM qayta tekshiriladi
    (token yaratilgandan keyin admin ro'yxatidan chiqarilgan bo'lishi mumkin)."""
    token = request.cookies.get(ADMIN_SESSION_COOKIE)
    if not token:
        return None
    payload = verify_admin_session_token(token)
    if not payload:
        return None
    uid = payload.get("uid")
    if not uid or not is_admin(uid):
        return None
    return uid


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check_auth(request: Request, credentials: HTTPBasicCredentials = Depends(security)):
    ip = _client_ip(request)
    now = time.time()
    _failed_attempts[ip] = [t for t in _failed_attempts[ip] if now - t < BLOCK_SECONDS]
    if len(_failed_attempts[ip]) >= MAX_LOGIN_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Juda ko'p noto'g'ri urinish. 15 daqiqadan keyin qayta urinib ko'ring.")

    if credentials is not None:
        correct_user = secrets.compare_digest(credentials.username, DASH_USER)
        correct_pass = secrets.compare_digest(credentials.password, DASH_PASS)
        if correct_user and correct_pass:
            return credentials.username
        _failed_attempts[ip].append(now)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Login yoki parol noto'g'ri",
            headers={"WWW-Authenticate": "Basic"},
        )

    # Basic auth sarlavhasi UMUMAN YO'Q (masalan Telegram Mini App ichidan
    # kelgan so'rov) - admin Mini App cookie'sini tekshiramiz.
    admin_uid = get_current_admin_webapp_user(request)
    if admin_uid is not None:
        return f"tg:{admin_uid}"

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Kirish kerak",
        headers={"WWW-Authenticate": "Basic"},
    )


# db(), now_str(), safe_parse_dt(), get_setting(), is_subscribed(),
# is_phone_blocked() - endi common/db.py'da BITTA joyda (bot.py bilan
# umumiy). Pastroqda import qilingan.

# ============================= TELEGRAM ORQALI KIRISH (shaxsiy kabinet) =============================
#
# Telegram Login Widget (https://core.telegram.org/widgets/login) botning
# domeniga (@BotFather -> /setdomain) bog'lanadi. Foydalanuvchi vidjetda
# "Log in with Telegram" bosgach, Telegram uni id/ism/username/auth_date va
# shu ma'lumotlarning BOT_TOKEN bilan hisoblangan HMAC-SHA256 xeshi (hash)
# bilan birga /auth/telegram-callback ga qaytaradi - biz shu xeshni QAYTA
# hisoblab, mos kelishini tekshiramiz (soxtalashtirib bo'lmaydi, chunki
# BOT_TOKEN faqat bizda va Telegram serverida bor). Shundan keyingina
# o'zimiz imzolagan xavfsiz cookie o'rnatiladi - parol/sessiya bazasi shart emas.

def verify_telegram_auth(params: dict) -> bool:
    if not BOT_TOKEN:
        return False
    check_hash = params.get("hash")
    if not check_hash:
        return False
    data = {k: v for k, v in params.items() if k not in ("hash", "next")}
    data_check_string = "\n".join(f"{k}={data[k]}" for k in sorted(data.keys()))
    secret_key = hashlib.sha256(BOT_TOKEN.encode()).digest()
    computed = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(computed, check_hash):
        return False
    try:
        auth_date = int(data.get("auth_date", 0))
    except (TypeError, ValueError):
        return False
    if time.time() - auth_date > 86400:
        return False
    return True


# ============================= TELEGRAM WEBAPP (Mini App) TEKSHIRUVI =============================
#
# Telegram Mini App (WebApp) ochilganda `Telegram.WebApp.initData` degan
# IMZOLANGAN satr beriladi - bu Login Widget BILAN BIR XIL emas, BOSHQA
# (lekin shunga o'xshash) algoritm ishlatadi: maxfiy kalit BOT_TOKEN'ning
# o'zi emas, balki "WebAppData" so'zi bilan HMAC-SHA256 qilib olinadi.
# Shu satrni QAYTA hisoblab solishtiramiz - faqat shu orqali WebApp ichidan
# kelgan so'rov HAQIQATDA qaysi Telegram foydalanuvchisiga tegishli ekanini
# ishonchli (soxtalashtirib bo'lmaydigan) tarzda bilib olamiz.

def verify_webapp_init_data(init_data: str, max_age_seconds: int = 86400):
    """To'g'ri bo'lsa - ichidagi `user` maydonini (dict: id/first_name/
    username va h.k.) qaytaradi, noto'g'ri/eskirgan bo'lsa - None."""
    if not BOT_TOKEN or not init_data:
        return None
    try:
        parsed = dict(urllib.parse.parse_qsl(init_data, strict_parsing=True))
    except ValueError:
        return None
    check_hash = parsed.pop("hash", None)
    if not check_hash:
        return None
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    computed = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(computed, check_hash):
        return None
    try:
        auth_date = int(parsed.get("auth_date", 0))
    except (TypeError, ValueError):
        return None
    if time.time() - auth_date > max_age_seconds:
        return None
    try:
        user = _json.loads(parsed.get("user", "{}"))
    except (TypeError, ValueError):
        return None
    if not user.get("id"):
        return None
    return user


# ============================= GOOGLE ("SIGN IN WITH GOOGLE") =============================
#
# Bizning butun tizim (kabinet, paywall/Limit, e'lon egaligi va h.k.)
# foydalanuvchini BITTA butun son `user_id` orqali taniydi - odatda bu
# Telegram'ning o'z ID'si. Google orqali kirgan odamning Telegram ID'si
# yo'q, shuning uchun Google hisobining barqaror "sub" (subject)
# maydonidan DETERMINISTIK (har safar BIR XIL natija beradigan),
# har doim MANFIY (shu bilan haqiqiy Telegram ID'lari - ular doim musbat -
# bilan HECH QACHON to'qnashmaydigan) sintetik ID yasaymiz. Alohida
# "google_sub -> user_id" moslashtirish jadvali SHART EMAS - xohlagan
# vaqtda "sub"dan qayta hisoblab topish mumkin.
GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"


def google_sub_to_user_id(sub: str) -> int:
    digest = hashlib.sha256(f"google-oauth-sub:{sub}".encode()).digest()
    n = int.from_bytes(digest[:8], "big") & 0x7FFFFFFFFFFFFFFF  # 63 bitli ishorasiz son
    return -n - 1  # har doim manfiy - Telegram user_id (doim musbat) bilan to'qnashmaydi


def build_google_auth_url(redirect_uri: str, next_path: str) -> str:
    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": next_path,
        "access_type": "online",
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_ENDPOINT}?{urllib.parse.urlencode(params)}"


async def exchange_google_code(code: str, redirect_uri: str):
    """`code`ni Google'ning token endpointida foydalanuvchi ma'lumotiga
    (sub/email/name) almashtiradi. Muvaffaqiyatsiz bo'lsa - None."""
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        return None
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            token_resp = await client.post(
                GOOGLE_TOKEN_ENDPOINT,
                data={
                    "code": code,
                    "client_id": GOOGLE_CLIENT_ID,
                    "client_secret": GOOGLE_CLIENT_SECRET,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            if token_resp.status_code != 200:
                return None
            access_token = token_resp.json().get("access_token")
            if not access_token:
                return None
            info_resp = await client.get(
                GOOGLE_USERINFO_ENDPOINT,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if info_resp.status_code != 200:
                return None
            info = info_resp.json()
    except Exception:
        return None
    if not info.get("sub"):
        return None
    return info


def create_session_token(uid: int, first_name: str, username: str) -> str:
    payload = {"uid": uid, "fn": first_name or "", "un": username or "", "iat": int(time.time())}
    raw = _json.dumps(payload, separators=(",", ":")).encode()
    b64 = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    sig = hmac.new(SESSION_SECRET.encode(), b64.encode(), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token: str):
    try:
        b64, sig = token.rsplit(".", 1)
        expected = hmac.new(SESSION_SECRET.encode(), b64.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        pad = "=" * (-len(b64) % 4)
        payload = _json.loads(base64.urlsafe_b64decode(b64 + pad))
        if time.time() - payload.get("iat", 0) > SESSION_MAX_AGE:
            return None
        return payload
    except Exception:
        return None


def get_current_tg_user(request: Request):
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    return verify_session_token(token)


# is_web_subscribed() nomi eskisi bilan qoldirilgan (ko'plab joyda
# ishlatiladi), lekin endi common/db.py'dagi umumiy is_subscribed()ning o'zi.
is_web_subscribed = is_subscribed



