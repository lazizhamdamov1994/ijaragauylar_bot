"""
"Uy egasi raqami" Mini App (Telegram WebApp) sahifasi - BARCHA ruxsat
tekshiruvlari (obuna/bepul ko'rish/bloklangan raqam/ban va h.k.) bot
tomonida (bot/menu.py: reveal_phone_core()) allaqachon o'tkazilgan va
ijobiy natija chiqqan. Bu sahifa faqat shu qarorni tasdiqlovchi qisqa
muddatli tokenni (common/mini_app_auth.py: create_phone_reveal_token())
tekshirib,
raqamni chiroyli, saytga mos ko'rinishda ko'rsatadi - o'z sessiyasi yoki
o'z paywall mantig'i YO'Q (ataylab - bitta joyda, bot tomonida qoladi).
"""
from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse

# MUHIM: bot/'dan import (web/api.py va web/account.py'dagi bilan bir xil,
# izohi o'sha yerda) - kanaldagi/botdagi bilan AYNAN bir xil, sof (import
# vaqtida yon ta'sirsiz) get_listing()/is_admin() qayta ishlatiladi.
from bot.db import get_listing
from bot.helpers import is_admin
from common.mini_app_auth import verify_phone_reveal_token
from web.render import CSS_VERSION, esc_html

router = APIRouter()


def _shell(body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="uz"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Uy egasi raqami</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@700;800&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/static/site.css?v={CSS_VERSION}">
<style>
  body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
  background:var(--bg-soft);padding:20px;}}
  .card{{width:100%;max-width:360px;background:var(--bg);border-radius:var(--radius-lg);
  box-shadow:var(--shadow-lg);padding:28px 24px;text-align:center;}}
</style></head>
<body>
{body}
<script>
if (window.Telegram && window.Telegram.WebApp) {{
  Telegram.WebApp.ready();
  Telegram.WebApp.expand();
}}
</script>
</body></html>"""


def _error_page(message: str) -> HTMLResponse:
    body = f"""<div class="card">
  <div style="font-size:38px;margin-bottom:10px;">⚠️</div>
  <div style="color:var(--muted);font-size:14px;line-height:1.5;">{esc_html(message)}</div>
</div>"""
    return HTMLResponse(_shell(body), status_code=400)


@router.get("/webapp/raqam", response_class=HTMLResponse)
def phone_miniapp(token: str = Query("")):
    payload = verify_phone_reveal_token(token)
    if not payload:
        return _error_page(
            "Havolaning amal qilish muddati tugagan. Botga qaytib, "
            "«Uy egasi raqami» tugmasini qaytadan bosing."
        )
    listing = get_listing(payload.get("lid"))
    if not listing or listing["status"] != "approved":
        return _error_page("Bu e'lon topilmadi yoki endi faol emas.")

    phone = listing["telefon"]
    # MUHIM: bot/helpers.py'dagi phone_reveal_text() bilan BIR XIL qoida -
    # agar e'lon egasi admin bo'lsa, @username ko'rsatilmaydi (admin test/
    # tizim uchun qo'ygan e'lonlarida shaxsiy akkaunti oshkor bo'lmasligi uchun).
    username = listing.get("username") if not is_admin(listing["user_id"]) else None
    msg_html = ""
    if username:
        msg_html = (
            f'<a class="mini-btn mini-btn-outline" href="https://t.me/{username}" '
            f'style="display:flex;align-items:center;justify-content:center;gap:8px;width:100%;'
            f'padding:14px;border-radius:var(--radius-pill);font-weight:700;font-size:15px;'
            f'text-decoration:none;background:var(--bg-soft);color:var(--ink);border:1px solid var(--line);">'
            f"\U0001F4AC Yozish</a>"
        )

    context_bits = []
    if listing.get("manzil"):
        context_bits.append(esc_html(listing["manzil"]))
    if listing.get("xona"):
        context_bits.append(f'{esc_html(listing["xona"])} xona')
    if listing.get("narx"):
        context_bits.append(esc_html(listing["narx"]))
    context_html = (
        f'<div style="font-size:13px;color:var(--ink-soft);margin:6px 0 18px;">{" · ".join(context_bits)}</div>'
        if context_bits else ""
    )

    body = f"""<div class="card">
  <div style="font-size:13px;color:var(--muted);font-weight:600;">\U0001F4DE Uy egasi raqami</div>
  {context_html}
  <div style="font-family:var(--font-display);font-size:30px;font-weight:800;color:var(--ink);
  letter-spacing:-.5px;margin:4px 0 22px;word-break:break-word;">{esc_html(phone)}</div>
  <a href="tel:{phone}" style="display:flex;align-items:center;justify-content:center;gap:8px;width:100%;
  padding:14px;border-radius:var(--radius-pill);font-weight:700;font-size:15px;text-decoration:none;
  background:var(--brand);color:#fff;margin-bottom:10px;">\U0001F4DE Qo'ng'iroq qilish</a>
  {msg_html}
</div>"""
    return HTMLResponse(_shell(body))
