"""
"Omad g'ildiragi" Telegram Mini App (WebApp) sahifasi - vizual aylanuvchi
baraban. Haqiqiy yutuq SERVER tomonida (common/lucky_wheel.py) hal qilinadi;
bu sahifa faqat natijani chiroyli animatsiya bilan ko'rsatadi (hech qachon
o'zi "yutuq o'ylab topmaydi" - bu xavfsizlik uchun ham muhim, aks holda
brauzer konsolidan firibgarlik qilish mumkin bo'lardi).
"""
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from common.lucky_wheel import draw_prize
from web.auth import verify_webapp_init_data
from web.render import CSS_VERSION

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/omad-gildiragi", response_class=HTMLResponse)
def wheel_page():
    return WHEEL_HTML.replace("__CSS_VERSION__", CSS_VERSION)


@router.post("/api/wheel/spin")
async def api_wheel_spin(request: Request):
    body = await request.json()
    init_data = body.get("initData") or ""
    user = verify_webapp_init_data(init_data)
    if not user:
        raise HTTPException(status_code=401, detail="Telegram orqali tasdiqlanmadi.")
    try:
        result = draw_prize(user["id"], user.get("first_name") or "", user.get("username") or "")
    except Exception:
        logger.exception("Omad g'ildiragi spin xatoligi (user_id=%s)", user.get("id"))
        raise HTTPException(status_code=500, detail="Xatolik yuz berdi, qaytadan urinib ko'ring.")
    return JSONResponse(result)


WHEEL_HTML = """<!DOCTYPE html>
<html lang="uz">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover">
<title>Omad g'ildiragi</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=Plus+Jakarta+Sans:wght@700;800&display=swap" rel="stylesheet">
<style>
  :root {
    --brand: #FF3B5C; --gold: #D6960B; --violet: #7C3AED; --ink: #101826; --muted: #6B7690;
    --bg: #ffffff; --bg-soft: #F6F8FA; --line: #ECEEF3;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
  html, body { width: 100%; height: 100%; overflow-x: hidden; }
  body {
    font-family: 'Inter', -apple-system, sans-serif; background: var(--bg); color: var(--ink);
    display: flex; flex-direction: column; align-items: center; padding: 20px 16px 36px; min-height: 100%;
  }
  h1 { font-family: 'Plus Jakarta Sans', sans-serif; font-size: 21px; font-weight: 800; margin-bottom: 4px; text-align: center; }
  .sub { font-size: 13px; color: var(--muted); text-align: center; margin-bottom: 22px; }

  .wheel-wrap { position: relative; width: min(82vw, 320px); height: min(82vw, 320px); margin-bottom: 26px; }
  .pointer {
    position: absolute; top: -4px; left: 50%; transform: translateX(-50%); z-index: 3;
    width: 0; height: 0; border-left: 14px solid transparent; border-right: 14px solid transparent;
    border-top: 22px solid var(--brand); filter: drop-shadow(0 2px 3px rgba(0,0,0,.25));
  }
  .wheel {
    width: 100%; height: 100%; border-radius: 50%; position: relative; overflow: hidden;
    border: 6px solid #fff; box-shadow: 0 0 0 3px var(--line), 0 18px 40px rgba(16,24,38,.18);
    transition: transform 4.5s cubic-bezier(.12,.67,.16,1);
  }
  .seg-label {
    position: absolute; transform: translate(-50%, -50%); width: 76px; text-align: center;
    font-size: 10.5px; font-weight: 800; color: var(--ink); line-height: 1.25;
  }
  .seg-label .e { font-size: 17px; display: block; margin-bottom: 1px; }
  .hub {
    position: absolute; top: 50%; left: 50%; transform: translate(-50%,-50%); z-index: 2;
    width: 56px; height: 56px; border-radius: 50%; background: linear-gradient(135deg, var(--brand), var(--gold));
    display: flex; align-items: center; justify-content: center; font-size: 24px; box-shadow: 0 4px 10px rgba(0,0,0,.2);
    border: 3px solid #fff;
  }

  .spin-btn {
    background: linear-gradient(135deg, var(--brand), #FF7A59); color: #fff; border: none; border-radius: 999px;
    padding: 15px 44px; font-size: 16px; font-weight: 800; cursor: pointer; box-shadow: 0 10px 24px rgba(255,59,92,.32);
    transition: transform .15s ease, opacity .15s ease;
  }
  .spin-btn:active { transform: scale(.96); }
  .spin-btn:disabled { opacity: .5; cursor: not-allowed; }
  .attempts-note { margin-top: 14px; font-size: 12.5px; color: var(--muted); }

  .result-card {
    display: none; position: fixed; inset: 0; background: rgba(16,24,38,.55); align-items: center; justify-content: center;
    padding: 24px; z-index: 10;
  }
  .result-card.open { display: flex; }
  .result-box {
    background: #fff; border-radius: 22px; padding: 30px 26px; text-align: center; max-width: 320px;
    box-shadow: 0 24px 50px rgba(0,0,0,.3);
  }
  .result-emoji { font-size: 46px; margin-bottom: 10px; }
  .result-title { font-size: 19px; font-weight: 800; margin-bottom: 6px; }
  .result-sub { font-size: 13.5px; color: var(--muted); margin-bottom: 20px; line-height: 1.5; }
  .result-close {
    background: var(--ink); color: #fff; border: none; border-radius: 999px; padding: 12px 28px;
    font-size: 14px; font-weight: 700; cursor: pointer;
  }
</style>
</head>
<body>

<h1>\U0001F3B0 Omad g'ildiragi</h1>
<div class="sub">G'ildirakni aylantiring va omadingizni sinab ko'ring!</div>

<div class="wheel-wrap">
  <div class="pointer"></div>
  <div class="wheel" id="wheel"></div>
  <div class="hub">\U0001F340</div>
</div>

<button class="spin-btn" id="spinBtn" onclick="spin()">Aylantirish</button>
<div class="attempts-note" id="attemptsNote"></div>

<div class="result-card" id="resultCard">
  <div class="result-box">
    <div class="result-emoji" id="resultEmoji">\U0001F389</div>
    <div class="result-title" id="resultTitle"></div>
    <div class="result-sub" id="resultSub"></div>
    <button class="result-close" onclick="closeResult()">Yopish</button>
  </div>
</div>

<script>
var tg = window.Telegram ? window.Telegram.WebApp : null;
if (tg) { tg.ready(); tg.expand(); }

var SEGMENTS = [
  { type: 'none',     label: "Yutqazdingiz",      emoji: "\U0001F614", color: "#F6F8FA" },
  { type: 'view_1',   label: "1 ta bepul ko'rish", emoji: "\U0001F441️", color: "#FFEBEF" },
  { type: 'none',     label: "Omad keyingi safar", emoji: "\U0001F340", color: "#F6F8FA" },
  { type: 'limit_1',  label: "1 kunlik Limit",     emoji: "\U0001F381", color: "#FDF3DE" },
  { type: 'none',     label: "Yutqazdingiz",       emoji: "\U0001F605", color: "#F6F8FA" },
  { type: 'view_1',   label: "1 ta bepul ko'rish", emoji: "\U0001F441️", color: "#FFEBEF" },
  { type: 'limit_5',  label: "5 kunlik Limit",     emoji: "\U0001F389", color: "#F1E9FE" },
  { type: 'limit_30', label: "30 kunlik SUPER",    emoji: "\U0001F451", color: "#E8F0FE" },
];
var N = SEGMENTS.length;
var SLICE = 360 / N;

var wheelEl = document.getElementById('wheel');
var gradParts = SEGMENTS.map(function(s, i) {
  var a0 = (i * SLICE).toFixed(2), a1 = ((i + 1) * SLICE).toFixed(2);
  return s.color + ' ' + a0 + 'deg ' + a1 + 'deg';
});
wheelEl.style.background = 'conic-gradient(' + gradParts.join(',') + ')';
// MUHIM: matnni AYLANTIRMAYMIZ (rotate qilsak, g'ildirakning pastki
// yarmida teskari/"boshi bilan osilgan" ko'rinib qolar edi) - buning
// o'rniga har bir labelni markazga nisbatan trigonometriya bilan
// hisoblangan (x,y) nuqtaga joylashtiramiz, matn doim TIK turadi.
// conic-gradient 12-soat (tepa) dan boshlab SOAT YO'NALISHIDA ketadi -
// shu bilan BIR XIL burchak hisobini ishlatamiz (mid - 90, soat yo'nalishida).
SEGMENTS.forEach(function(s, i) {
  var mid = (i + 0.5) * SLICE - 90;
  var rad = mid * Math.PI / 180;
  var r = 34; // markazdan % masofa (radius)
  var x = 50 + r * Math.cos(rad);
  var y = 50 + r * Math.sin(rad);
  var el = document.createElement('div');
  el.className = 'seg-label';
  el.style.left = x + '%';
  el.style.top = y + '%';
  el.innerHTML = '<span class="e">' + s.emoji + '</span>' + s.label;
  wheelEl.appendChild(el);
});

var currentRotation = 0;
var spinning = false;

function pickSegmentIndex(prizeType) {
  var matches = [];
  SEGMENTS.forEach(function(s, i) { if (s.type === prizeType) matches.push(i); });
  if (!matches.length) matches = [0];
  return matches[Math.floor(Math.random() * matches.length)];
}

async function spin() {
  if (spinning) return;
  spinning = true;
  var btn = document.getElementById('spinBtn');
  btn.disabled = true;

  var initData = tg ? tg.initData : '';
  var res, data;
  try {
    res = await fetch('/api/wheel/spin', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ initData: initData }),
    });
    data = await res.json();
  } catch (err) {
    spinning = false; btn.disabled = false;
    alert("Internet aloqasida muammo. Qaytadan urinib ko'ring.");
    return;
  }
  if (!res.ok) {
    spinning = false; btn.disabled = false;
    alert(data.detail || "Xatolik yuz berdi.");
    return;
  }
  if (data.status === 'no_attempts') {
    spinning = false;
    document.getElementById('attemptsNote').textContent =
      "Bugun uchun " + data.max_attempts + " ta urinishingiz tugadi. Ertaga qayting!";
    btn.disabled = true;
    btn.textContent = "Urinishlar tugadi";
    return;
  }

  var idx = pickSegmentIndex(data.prize_type);
  var targetMid = (idx + 0.5) * SLICE;
  // Pointer tepada (0deg) turibdi - g'ildirakni shu segment TEPAGA kelguncha
  // aylantiramiz, ustiga bir necha TO'LIQ aylanish qo'shib (hayajon uchun).
  var fullSpins = 5 + Math.floor(Math.random() * 2);
  var finalRotation = currentRotation + fullSpins * 360 + (360 - targetMid);
  currentRotation = finalRotation % 360;
  wheelEl.style.transform = 'rotate(' + finalRotation + 'deg)';

  setTimeout(function() {
    showResult(data);
    spinning = false;
    if (data.remaining_attempts > 0) {
      btn.disabled = false;
      document.getElementById('attemptsNote').textContent = "Qolgan urinishlaringiz: " + data.remaining_attempts;
    } else {
      btn.disabled = true;
      btn.textContent = "Urinishlar tugadi";
      document.getElementById('attemptsNote').textContent = "Bugun uchun urinishlaringiz tugadi. Ertaga qayting!";
    }
  }, 4600);
}

function showResult(data) {
  var titleEl = document.getElementById('resultTitle');
  var subEl = document.getElementById('resultSub');
  var emojiEl = document.getElementById('resultEmoji');
  if (data.prize_type === 'none') {
    emojiEl.textContent = "\U0001F614";
    titleEl.textContent = "Afsus, bu safar yutqazdingiz";
    subEl.textContent = "Ertaga yangi imkoniyatlar bo'ladi - omad tilaymiz!";
  } else {
    emojiEl.textContent = "\U0001F389";
    titleEl.textContent = "Tabriklaymiz! " + data.label;
    subEl.textContent = data.expire_at
      ? ("Limitingiz endi " + data.expire_at.slice(0, 10) + " gacha amal qiladi.")
      : "Bu yutuq botdagi profilingizga darhol qo'shildi.";
  }
  document.getElementById('resultCard').classList.add('open');
}

function closeResult() {
  document.getElementById('resultCard').classList.remove('open');
  if (tg) { tg.close(); }
}
</script>
</body>
</html>"""
