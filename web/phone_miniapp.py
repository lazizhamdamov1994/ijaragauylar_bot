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
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse

# MUHIM: bot/'dan import (web/api.py va web/account.py'dagi bilan bir xil,
# izohi o'sha yerda) - kanaldagi/botdagi bilan AYNAN bir xil, sof (import
# vaqtida yon ta'sirsiz) get_listing()/is_admin() qayta ishlatiladi.
# evaluate_phone_reveal() - "Uy egasi raqami" uchun YAGONA qaror mantig'i
# (reveal_phone_core() ham shu funksiyani chaqiradi) - shu orqali Direct
# Link Mini App (pastda) va botning o'zi BITTA manbadan ishlaydi.
from bot.db import get_listing
from bot.helpers import is_admin
from bot.menu import evaluate_phone_reveal
from common.config import ADMIN_IDS, SESSION_COOKIE, SESSION_MAX_AGE
from common.mini_app_auth import create_phone_reveal_token, verify_phone_reveal_token
from web.auth import create_session_token, verify_webapp_init_data
from web.listings_data import current_subscription_days, current_subscription_price
from web.pages import notify_telegram
from web.render import CSS_VERSION, esc_html, t, webapp_chrome_html

router = APIRouter()

# Direct Link Mini App orqali (web_app/initData emas, oddiy url= tugma +
# t.me/BOT/SHORTNAME?startapp= formati) kelgan so'rovlar uchun -
# evaluate_phone_reveal() statusiga mos, foydalanuvchiga ko'rsatiladigan
# xato matnlari (reveal_phone_core() dagi matnlar bilan BIR XIL).
_LAUNCH_ERROR_MESSAGES = {
    "banned": "⚠️ Sizga botdan foydalanish cheklangan. Savollar bo'lsa, adminga murojaat qiling.",
    "throttled": "⚠️ Bugun juda ko'p raqam ko'rdingiz - xavfsizlik maqsadida vaqtincha to'xtatildi. Ertaga davom etishingiz mumkin.",
    "not_found": "⚠️ Kechirasiz, bu e'lon topilmadi yoki hali tasdiqlanmagan.",
    "expired": "✅ Bu uy allaqachon topshirilgan (ijaraga berilgan).",
    "moderator_restricted": "⚠️ Kechirasiz, bu e'lon raqamini siz ko'rolmaysiz — moderator sifatida faqat o'zingiz joylagan e'lonlar bilan ishlay olasiz.",
    "blocked_phone": "⚠️ Ehtiyot bo'ling! Bu raqam bo'yicha oldin shikoyat qayd etilgan.",
}


def _shell(body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="uz"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Uy egasi raqami</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@700;800&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/static/site.css?v={CSS_VERSION}">
<style>
  body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
  background:radial-gradient(120% 90% at 50% -10%, #FFEBEF 0%, var(--bg-soft) 55%);padding:20px;}}
  .card{{width:100%;max-width:360px;background:var(--bg);border-radius:var(--radius-lg);
  box-shadow:var(--shadow-lg);padding:32px 24px 28px;text-align:center;}}
  .phone-badge{{width:52px;height:52px;border-radius:50%;margin:0 auto 14px;display:flex;
  align-items:center;justify-content:center;font-size:24px;
  background:linear-gradient(135deg,var(--brand),var(--brand-dark));
  box-shadow:0 8px 20px -6px rgba(255,59,92,.55);}}
</style></head>
<body>
{webapp_chrome_html()}
{body}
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
  <div class="phone-badge">\U0001F4DE</div>
  <div style="font-size:13px;color:var(--muted);font-weight:700;text-transform:uppercase;letter-spacing:.3px;">Uy egasi raqami</div>
  {context_html}
  <div style="font-family:var(--font-display);font-size:30px;font-weight:800;color:var(--ink);
  letter-spacing:-.5px;margin:4px 0 22px;word-break:break-word;">{esc_html(phone)}</div>
  <a href="tel:{phone}" style="display:flex;align-items:center;justify-content:center;gap:8px;width:100%;
  padding:14px;border-radius:var(--radius-pill);font-weight:700;font-size:15px;text-decoration:none;
  background:var(--brand);color:#fff;margin-bottom:10px;">\U0001F4DE Qo'ng'iroq qilish</a>
  {msg_html}
</div>"""
    return HTMLResponse(_shell(body))


@router.get("/webapp/limit-info", response_class=HTMLResponse)
def webapp_limit_info(listing_id: str = Query(""), price: int = Query(0), days: int = Query(0)):
    """Zero-hop oqimda "need_limit" holati uchun - karta raqami TO'G'RIDAN-
    TO'G'RI chiqmaydi, avval nega ko'rinmayotgani uz+ru tilda tushuntiriladi
    va "Limit sotib olish" tugmasi bosilgandagina /kabinet/limit (karta +
    chek yuklash) ochiladi."""
    price = price or current_subscription_price()
    days = days or current_subscription_days()
    buy_next = f"/kabinet/limit?listing_id={esc_html(listing_id)}" if listing_id else "/kabinet/limit"

    body = f"""<div class="card">
  <div class="phone-badge" style="background:linear-gradient(135deg,#9AA3AF,#5B6472);box-shadow:0 8px 20px -6px rgba(91,100,114,.45);">\U0001F512</div>
  <div style="font-size:13px;color:var(--muted);font-weight:700;text-transform:uppercase;letter-spacing:.3px;margin-bottom:14px;">Limit kerak</div>
  <div style="font-size:14.5px;color:var(--ink);line-height:1.55;">{esc_html(t("uz", "paywall_no_limit_msg"))}</div>
  <div style="font-size:13px;color:var(--muted);line-height:1.5;margin-top:8px;">{esc_html(t("ru", "paywall_no_limit_msg"))}</div>
  <div style="background:var(--bg-soft);border-radius:14px;padding:12px;margin:18px 0;">
    <div style="font-family:var(--font-display);font-size:21px;font-weight:800;color:var(--ink);">{price:,} so'm
      <span style="font-size:13px;font-weight:600;color:var(--muted);"> / {days} kun</span></div>
  </div>
  <a href="{buy_next}" style="display:flex;align-items:center;justify-content:center;gap:8px;width:100%;
  padding:14px;border-radius:var(--radius-pill);font-weight:700;font-size:15px;text-decoration:none;
  background:var(--brand);color:#fff;">\U0001F513 Limit sotib olish</a>
</div>"""
    return HTMLResponse(_shell(body))


def _launch_shell(inner: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="uz"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Yuklanmoqda...</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<link rel="stylesheet" href="/static/site.css?v={CSS_VERSION}">
<style>
  body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
  background:var(--bg-soft);padding:20px;}}
  .card{{width:100%;max-width:360px;background:var(--bg);border-radius:var(--radius-lg);
  box-shadow:var(--shadow-lg);padding:32px 24px;text-align:center;}}
  .spinner{{width:34px;height:34px;border-radius:50%;border:3px solid var(--line);
  border-top-color:var(--brand);animation:sp .8s linear infinite;margin:0 auto 16px;}}
  @keyframes sp{{to{{transform:rotate(360deg)}}}}
</style></head>
<body>
{webapp_chrome_html()}
<div class="card" id="launchCard">{inner}</div>
<script>
(function() {{
  var tg = window.Telegram && window.Telegram.WebApp;
  var card = document.getElementById('launchCard');
  function showError(msg) {{
    card.innerHTML = '<div style="font-size:38px;margin-bottom:10px;">⚠️</div>'
      + '<div style="color:var(--muted);font-size:14px;line-height:1.5;">' + msg + '</div>';
  }}
  if (!tg || !tg.initData) {{
    showError('Bu sahifa faqat Telegram ilovasi ichida ishlaydi.');
    return;
  }}
  tg.ready();
  tg.expand();
  var startParam = (tg.initDataUnsafe && tg.initDataUnsafe.start_param) || '';
  fetch('/webapp/launch-verify', {{
    method: 'POST',
    headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify({{init_data: tg.initData, start_param: startParam}}),
  }}).then(function(r) {{ return r.json(); }}).then(function(data) {{
    if (data.action === 'redirect') {{
      window.location.href = data.to;
    }} else {{
      showError(data.message || 'Xatolik yuz berdi.');
    }}
  }}).catch(function() {{
    showError('Internet aloqasida xatolik.');
  }});
}})();
</script>
</body></html>"""


@router.get("/webapp/launch", response_class=HTMLResponse)
def webapp_launch_page():
    """Direct Link Mini App'ning YAGONA kirish nuqtasi - @BotFather'da
    (/newapp) shu URL 'Web App URL' sifatida BIR MARTA ro'yxatdan
    o'tkaziladi (common/config.py: MINI_APP_SHORT_NAME). Kanal postidagi
    "Uy egasi raqami" tugmasi (t.me/BOT/SHORTNAME?startapp=phone_<id>)
    bosilganda ZERO-HOP ochiladigan BIRINCHI sahifa - bot chatiga sira
    kirmaydi. Telegram.WebApp.initDataUnsafe.start_param'ni o'qib,
    /webapp/launch-verify'ga yuboradi va natijaga (muvaffaqiyat -> raqam
    kartasi, limit kerak -> /kabinet/limit, xato -> matn) qarab harakat
    qiladi - hammasi BITTA ochilishda, qo'shimcha tugma bosmasdan."""
    inner = '<div class="spinner"></div><div style="color:var(--muted);font-size:14px;">Yuklanmoqda...</div>'
    return HTMLResponse(_launch_shell(inner))


@router.post("/webapp/launch-verify")
async def webapp_launch_verify(request: Request):
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Noto'g'ri so'rov.")

    user = verify_webapp_init_data(body.get("init_data", ""))
    if not user:
        return JSONResponse({"action": "error", "message": "Tasdiqlashda xatolik. Botni qayta ishga tushiring."})
    uid = user["id"]
    start_param = (body.get("start_param") or "").strip()

    # Har doim sessiya cookie o'rnatamiz (Login Widget bilan BIR XIL) - shu
    # orqali keyingi qadam (/webapp/raqam, /kabinet/limit, /kabinet) qo'shimcha
    # hop'siz, to'g'ridan-to'g'ri ishlaydi.
    session_token = create_session_token(uid, user.get("first_name", ""), user.get("username", ""))

    def _with_session_cookie(resp: JSONResponse) -> JSONResponse:
        resp.set_cookie(SESSION_COOKIE, session_token, max_age=SESSION_MAX_AGE, httponly=True, secure=True, samesite="lax")
        return resp

    if start_param.startswith("phone_"):
        try:
            listing_id = int(start_param.split("_", 1)[1])
        except (IndexError, ValueError):
            listing_id = None

        result = await evaluate_phone_reveal(uid, listing_id, username=user.get("username"), full_name=user.get("first_name", ""))
        status = result["status"]

        if status == "ok":
            if result.get("abuse_reason"):
                alert_text = (
                    f"\U0001F6A8 <b>Shubhali faollik</b>: user_id {uid} — {esc_html(result['abuse_reason'])}.\n"
                    "\U0001F4CA Batafsil: admin panel → «Xavfli foydalanuvchilar»."
                )
                for admin_id in ADMIN_IDS:
                    await notify_telegram(admin_id, alert_text)
            phone_token = create_phone_reveal_token(listing_id, uid)
            return _with_session_cookie(JSONResponse({"action": "redirect", "to": f"/webapp/raqam?token={phone_token}"}))

        if status == "need_limit":
            info_url = f"/webapp/limit-info?price={result['price']}&days={result['days']}"
            if listing_id:
                info_url += f"&listing_id={listing_id}"
            return _with_session_cookie(JSONResponse({"action": "redirect", "to": info_url}))

        message = _LAUNCH_ERROR_MESSAGES.get(status, "Xatolik yuz berdi.")
        return JSONResponse({"action": "error", "message": message})

    # Noma'lum/bo'sh start_param - xavfsiz standart holat sifatida shaxsiy
    # kabinetga yo'naltiramiz (kelajakda boshqa startapp turlari qo'shilsa ham).
    return _with_session_cookie(JSONResponse({"action": "redirect", "to": "/kabinet"}))
