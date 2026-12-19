"""
Admin panel (/admin) - parol bilan himoyalangan, ichki boshqaruv sahifasi.
Butun HTML/CSS/JS bitta statik shablon (server tomonidan hisoblanadigan
o'zgaruvchi yo'q - ma'lumotlar JS orqali /api/* dan olinadi).
"""
import html
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse

from bot.db import list_group_trusted_posters
# MUHIM: bot/'dan import (boshqa web/ fayllaridagi bilan bir xil naqsh) -
# admin ro'yxati BITTA joyda qolishi uchun.
from bot.helpers import is_admin
from web.auth import ADMIN_SESSION_COOKIE, ADMIN_SESSION_MAX_AGE, check_auth, create_admin_session_token, verify_webapp_init_data
from web.render import webapp_chrome_html

router = APIRouter()

# ============================= SAHIFALAR =============================

@router.post("/auth/admin-webapp-login")
async def admin_webapp_login(request: Request):
    """Telegram Mini App (WebApp) ichidan chaqiriladi - '/webapp-entry-admin'
    sahifasi initData'ni shu yerga yuboradi. Faqat is_admin() TASDIQLAGAN
    foydalanuvchiga ALOHIDA admin-sessiya cookie o'rnatiladi (oddiy
    foydalanuvchi SESSION_COOKIE'sidan BUTUNLAY ALOHIDA, almashtirib
    bo'lmaydigan imzo namespace'i bilan - web/auth.py: ADMIN_SESSION_COOKIE)."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Noto'g'ri so'rov.")
    user = verify_webapp_init_data(body.get("init_data", ""))
    if not user:
        raise HTTPException(status_code=403, detail="Telegram WebApp tasdiqlash muvaffaqiyatsiz tugadi.")
    uid = user["id"]
    if not is_admin(uid):
        raise HTTPException(status_code=403, detail="Sizda admin huquqi yo'q.")
    token = create_admin_session_token(uid)
    resp = JSONResponse({"ok": True})
    resp.set_cookie(ADMIN_SESSION_COOKIE, token, max_age=ADMIN_SESSION_MAX_AGE, httponly=True, secure=True, samesite="lax")
    return resp


@router.get("/webapp-entry-admin", response_class=HTMLResponse)
def webapp_entry_admin_page(next: str = Query("/admin")):
    """'/webapp-entry'ning admin versiyasi - /auth/admin-webapp-login'ga
    yuboradi (oddiy /auth/webapp-login'ga EMAS - ikkalasi butunlay boshqa
    cookie/huquq)."""
    if not next.startswith("/") or next.startswith("//"):
        next = "/admin"
    next_json = json.dumps(next)
    html_page = f"""<!DOCTYPE html>
<html lang="uz"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Kirilmoqda...</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
body{{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#fff;color:#888;font-size:14px;}}
</style>
</head>
<body>
<div id="msg">Yuklanmoqda...</div>
<script>
(function(){{
  var tg = window.Telegram && window.Telegram.WebApp;
  if (!tg || !tg.initData) {{
    document.getElementById('msg').textContent = 'Bu sahifa faqat Telegram ilovasi ichida ishlaydi.';
    return;
  }}
  tg.ready();
  fetch('/auth/admin-webapp-login', {{
    method: 'POST',
    headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify({{init_data: tg.initData}}),
  }}).then(function(r){{
    if (r.ok) {{
      window.location.href = {next_json};
    }} else {{
      document.getElementById('msg').textContent = 'Sizda admin huquqi yo\\'q yoki tasdiqlashda xatolik.';
    }}
  }}).catch(function(){{
    document.getElementById('msg').textContent = 'Internet aloqasida xatolik.';
  }});
}})();
</script>
</body></html>"""
    return HTMLResponse(html_page)


@router.get("/admin", response_class=HTMLResponse)
def dashboard_page(user: str = Depends(check_auth)):
    return ADMIN_HTML


@router.get("/admin/ishonchli-elonchilar", response_class=HTMLResponse)
def group_trusted_posters_page(user: str = Depends(check_auth)):
    """Talabalar guruhida a'zolarning o'zi ovoz berib tasdiqlagan
    "ishonchli e'lon beruvchilar" ro'yxati (bot/flow_student_group.py'dagi
    groupvouch_router shakllantiradi) - oddiy, bitta jadvalli sahifa."""
    rows = list_group_trusted_posters()
    if rows:
        body = "".join(
            f"<tr><td>{html.escape(str(r['user_id']))}</td>"
            f"<td>{html.escape(r['full_name'] or '')}</td>"
            f"<td>{('@' + html.escape(r['username'])) if r['username'] else '—'}</td>"
            f"<td>#{html.escape(str(r['source_listing_id'] or ''))}</td>"
            f"<td>{html.escape((r['trusted_at'] or '')[:16])}</td></tr>"
            for r in rows
        )
    else:
        body = "<tr><td colspan='5' class='empty'>Hali hech kim ishonchli deb belgilanmagan.</td></tr>"
    return f"""<!DOCTYPE html>
<html lang="uz"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Ishonchli e'lon beruvchilar - Admin Panel</title>
<style>
  :root {{ --brand: #FF3B5C; --ink: #101826; --muted: #6B7690; --line: #EAEDF3; --bg: #F5F7FB; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, 'Segoe UI', Roboto, sans-serif; background: var(--bg); color: var(--ink); margin: 0; padding: 32px 24px; }}
  h1 {{ font-size: 22px; margin: 0 0 4px; }}
  p.sub {{ color: var(--muted); margin: 0 0 24px; font-size: 14px; }}
  a.back {{ color: var(--brand); text-decoration: none; font-size: 14px; display: inline-block; margin-bottom: 16px; }}
  table {{ width: 100%; max-width: 900px; border-collapse: collapse; background: #fff; border-radius: 12px; overflow: hidden; box-shadow: 0 2px 8px rgba(16,24,38,0.06); }}
  th, td {{ text-align: left; padding: 12px 16px; font-size: 14px; border-bottom: 1px solid var(--line); }}
  th {{ background: #fafbfd; color: var(--muted); font-weight: 600; font-size: 12px; text-transform: uppercase; }}
  tr:last-child td {{ border-bottom: none; }}
  td.empty {{ text-align: center; color: var(--muted); padding: 32px; }}
</style></head>
<body>
  <a class="back" href="/admin">&larr; Admin panelga qaytish</a>
  <h1>✅ Ishonchli e'lon beruvchilar</h1>
  <p class="sub">Talabalar guruhida a'zolarning o'zi ovoz berib tasdiqlagan foydalanuvchilar ro'yxati ({len(rows)} ta).</p>
  <table>
    <thead><tr><th>User ID</th><th>Ism</th><th>Username</th><th>Manba e'lon</th><th>Qachon</th></tr></thead>
    <tbody>{body}</tbody>
  </table>
</body></html>"""




# ============================= ADMIN PANEL HTML (PRO) =============================

ADMIN_HTML = """<!DOCTYPE html>
<html lang="uz">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>Admin Panel - Ijaraga Uylar</title>
<link rel="icon" href="/logo.png">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap" rel="stylesheet">
<style>
  :root {
    --brand: #FF3B5C; --brand-dark: #E01E45; --brand-light: #FFEBEF;
    --brand-grad: linear-gradient(135deg, #FF3B5C 0%, #FF6B8B 100%);
    --ink: #101826; --ink-soft: #47526B; --muted: #6B7690; --line: #EAEDF3;
    --bg: #F6F6FA; --card: #ffffff;
    --sidebar-w: 248px;
    --side-bg: linear-gradient(170deg, #1F1420 0%, #150D16 55%, #1B1017 100%);
    --side-ink: #C6C1D1; --side-ink-dim: #726C80; --side-ink-strong: #ffffff;
    --radius: 12px; --radius-lg: 18px; --radius-pill: 999px;
    --shadow-xs: 0 1px 2px rgba(16,24,38,0.05);
    --shadow: 0 2px 10px rgba(16,24,38,0.07), 0 1px 2px rgba(16,24,38,0.05);
    --shadow-md: 0 14px 34px rgba(16,24,38,0.14), 0 2px 8px rgba(16,24,38,0.06);
    --shadow-brand: 0 8px 20px rgba(255,59,92,.30);
    --ease: cubic-bezier(.2,.8,.2,1);
    --font-display: 'Plus Jakarta Sans', 'Inter', -apple-system, 'Segoe UI', Roboto, sans-serif;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
  html, body { width: 100%; overflow-x: hidden; }
  body {
    font-family: 'Inter', -apple-system, 'Segoe UI', Roboto, sans-serif; background: var(--bg); color: var(--ink);
    font-size: 14px; -webkit-font-smoothing: antialiased; position: relative;
  }
  body::before {
    content: ''; position: fixed; inset: 0; z-index: -1; pointer-events: none;
    background:
      radial-gradient(1100px 480px at 12% -8%, rgba(255,59,92,.055), transparent 60%),
      radial-gradient(900px 480px at 100% 0%, rgba(37,99,235,.045), transparent 55%),
      radial-gradient(700px 420px at 50% 100%, rgba(147,51,234,.035), transparent 60%);
  }
  h1, h2, .panel h2, .kpi-card .value, .side-brand, .fb-val, .modal-box h3 { font-family: var(--font-display); }
  ::selection { background: var(--brand-light); color: var(--brand-dark); }
  ::-webkit-scrollbar { width: 9px; height: 9px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb { background: #D7DCE6; border-radius: 10px; }
  ::-webkit-scrollbar-thumb:hover { background: #B9C1D1; }

  /* ===== SIDEBAR ===== */
  #sidebar {
    position: fixed; top: 0; left: 0; bottom: 0; width: var(--sidebar-w); background: var(--side-bg);
    border-right: none; padding: 20px 14px; z-index: 100; overflow-y: auto;
    box-shadow: 6px 0 28px rgba(10,4,8,.22);
  }
  #sidebar::-webkit-scrollbar-thumb { background: rgba(255,255,255,.14); }
  #sidebar::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,.22); }
  .side-brand { display: flex; align-items: center; gap: 10px; padding: 6px 10px 22px; font-weight: 800; font-size: 16px; letter-spacing: -.2px; color: var(--side-ink-strong); }
  .side-brand img { width: 34px; height: 34px; border-radius: 10px; box-shadow: 0 4px 12px rgba(0,0,0,.35); }
  .side-nav a {
    display: flex; align-items: center; gap: 11px; padding: 10.5px 12px; border-radius: 11px;
    color: var(--side-ink); font-weight: 600; font-size: 13.5px; margin-bottom: 2px; cursor: pointer;
    transition: background .18s var(--ease), color .18s var(--ease), transform .12s var(--ease); position: relative;
  }
  .side-nav a:hover { background: rgba(255,255,255,.07); color: var(--side-ink-strong); }
  .side-nav a:active { transform: scale(.98); }
  .side-nav a.active { background: linear-gradient(135deg, rgba(255,59,92,.28), rgba(255,59,92,.10)); color: var(--side-ink-strong); font-weight: 700; box-shadow: inset 0 0 0 1px rgba(255,59,92,.22); }
  .side-nav a.active::before { content: ''; position: absolute; left: -14px; top: 8px; bottom: 8px; width: 3px; border-radius: 0 4px 4px 0; background: var(--brand-grad); box-shadow: 0 0 10px rgba(255,59,92,.6); }
  .side-nav .icon { font-size: 17px; width: 20px; text-align: center; }
  .side-group-label { font-size: 10px; font-weight: 800; color: var(--side-ink-dim); text-transform: uppercase; letter-spacing: .8px; padding: 16px 12px 6px; }
  .side-group-label:first-child { padding-top: 4px; }
  .side-badge { background: var(--brand); background: var(--brand-grad); color: #fff; font-size: 10px; font-weight: 800; padding: 1px 6px; border-radius: var(--radius-pill); margin-left: auto; box-shadow: 0 2px 6px rgba(255,59,92,.35); }
  .side-badge:empty { display: none; }
  .side-live {
    margin-top: 20px; padding: 10px 12px; background: rgba(34,197,94,.14); border-radius: 11px;
    display: flex; align-items: center; gap: 8px; font-size: 12px; font-weight: 700; color: #4ADE80;
    border: 1px solid rgba(74,222,128,.18);
  }
  .pulse-dot { width: 7px; height: 7px; border-radius: 50%; background: #22C55E; box-shadow: 0 0 0 rgba(34,197,94,.5); animation: pulse 1.6s infinite; }
  @keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(34,197,94,.45); opacity: 1; } 70% { box-shadow: 0 0 0 6px rgba(34,197,94,0); opacity: .55; } 100% { box-shadow: 0 0 0 0 rgba(34,197,94,0); opacity: 1; } }

  #content { margin-left: var(--sidebar-w); padding: 28px 32px 56px; max-width: 1440px; }

  @media (max-width: 900px) {
    #sidebar {
      top: auto; bottom: 0; left: 0; right: 0; width: 100%; height: auto; border-right: none;
      padding: 8px 8px calc(8px + env(safe-area-inset-bottom)); display: flex; justify-content: space-around;
      background: linear-gradient(180deg, rgba(21,13,17,.94), rgba(16,10,14,.98));
      backdrop-filter: blur(18px) saturate(140%); -webkit-backdrop-filter: blur(18px) saturate(140%);
      box-shadow: 0 -10px 30px rgba(0,0,0,.28);
    }
    .side-brand, .side-live, .side-group-label { display: none; }
    .side-nav {
      display: flex; width: 100%; justify-content: flex-start; overflow-x: auto;
      -webkit-overflow-scrolling: touch; flex-wrap: nowrap;
    }
    .side-nav a { flex: 0 0 auto; flex-direction: column; gap: 3px; font-size: 10.5px; padding: 8px 10px; text-align: center; position: relative; }
    .side-nav a.active::before { left: 50%; top: -8px; bottom: auto; transform: translateX(-50%); width: 18px; height: 3px; border-radius: 4px; }
    .side-badge { position: absolute; margin-left: 0; transform: translate(8px, -8px); }
    #content { margin-left: 0; padding: 18px 14px 90px; }
  }

  @media (max-width: 480px) {
    .page-head h1 { font-size: 19px; }
    .kpi-card, .panel { padding: 16px; }
    .modal-box { padding: 18px; }
  }

  .page-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; flex-wrap: wrap; gap: 10px; }
  .page-head h1 { font-size: 22px; font-weight: 800; letter-spacing: -0.4px; }

  .tab-page { display: none; }
  .tab-page.active { display: block; animation: fadein .25s var(--ease); }
  @keyframes fadein { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }

  .kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; margin-bottom: 28px; }
  .kpi-card { background: linear-gradient(180deg, #ffffff 0%, #fcfcff 100%); border: 1px solid var(--line); border-radius: var(--radius-lg); padding: 20px; box-shadow: var(--shadow); transition: transform .22s var(--ease), box-shadow .22s var(--ease); }
  .kpi-card:hover { transform: translateY(-3px); box-shadow: var(--shadow-md); }
  .kpi-card .icon-badge { width: 40px; height: 40px; border-radius: 12px; display: flex; align-items: center; justify-content: center; font-size: 18px; margin-bottom: 12px; color: #fff; }
  .kpi-card .label { font-size: 12px; color: var(--muted); font-weight: 600; margin-bottom: 4px; }
  .kpi-card .value { font-size: 26px; font-weight: 800; letter-spacing: -0.5px; }
  .kpi-card .trend { display: inline-flex; align-items: center; gap: 3px; font-size: 11.5px; font-weight: 700; margin-top: 8px; padding: 3px 9px; border-radius: var(--radius-pill); }
  .trend.up { color: #1A7A3C; background: #E7F6EC; }
  .trend.down { color: #C0362C; background: #FDEDEB; }
  .trend.flat { color: var(--muted); background: var(--bg); }
  .icon-pink { background: linear-gradient(135deg, var(--brand) 0%, #FF6B8B 100%); box-shadow: 0 6px 16px rgba(255,59,92,.32); }
  .icon-blue { background: linear-gradient(135deg, #2563EB 0%, #60A5FA 100%); box-shadow: 0 6px 16px rgba(37,99,235,.30); }
  .icon-green { background: linear-gradient(135deg, #16A34A 0%, #4ADE80 100%); box-shadow: 0 6px 16px rgba(22,163,74,.30); }
  .icon-purple { background: linear-gradient(135deg, #9333EA 0%, #C084FC 100%); box-shadow: 0 6px 16px rgba(147,51,234,.30); }
  .icon-orange { background: linear-gradient(135deg, #D97706 0%, #FBBF24 100%); box-shadow: 0 6px 16px rgba(217,119,6,.30); }

  .charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 28px; }
  @media (max-width: 980px) { .charts-grid { grid-template-columns: 1fr; } }
  .panel { background: linear-gradient(180deg, #ffffff 0%, #fcfcff 100%); border: 1px solid var(--line); border-radius: var(--radius-lg); padding: 20px; box-shadow: var(--shadow); }
  .panel h2 { font-size: 15px; font-weight: 800; margin-bottom: 3px; letter-spacing: -.2px; }
  .panel .panel-sub { font-size: 12.5px; color: var(--muted); margin-bottom: 16px; line-height: 1.5; }
  .chart-box { height: 250px; position: relative; }

  #map { height: 460px; border-radius: var(--radius-lg); width: 100%; box-shadow: var(--shadow); }
  .price-label { background: var(--brand); color: #fff; font-weight: 700; font-size: 12px; padding: 2px 8px; border-radius: 10px; border: 2px solid #fff; box-shadow: 0 1px 4px rgba(0,0,0,.3); white-space: nowrap; }
  .price-label::before { border-top-color: var(--brand) !important; }
  .post-link-btn { display: inline-block; margin-top: 8px; background: var(--brand-grad); color: #fff !important; text-decoration: none; padding: 7px 15px; border-radius: var(--radius-pill); font-size: 13px; font-weight: 700; box-shadow: var(--shadow-brand); transition: transform .15s var(--ease); }
  .post-link-btn:hover { transform: translateY(-1px); }

  .top-list { display: flex; flex-direction: column; gap: 8px; }
  .top-item { display: flex; align-items: center; justify-content: space-between; padding: 10px 12px; background: var(--bg); border-radius: 10px; transition: background .15s var(--ease); }
  .top-item:hover { background: var(--brand-light); }
  .top-item .ti-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .top-item .ti-rank { width: 23px; height: 23px; border-radius: 50%; background: var(--brand-light); color: var(--brand); font-size: 11px; font-weight: 800; display: flex; align-items: center; justify-content: center; flex-shrink: 0; }
  .top-item .ti-name { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 220px; }
  .top-item .ti-clicks { font-size: 12px; font-weight: 700; color: #D97706; white-space: nowrap; }
  .empty-note { color: var(--muted); font-size: 13px; text-align: center; padding: 28px 20px; }

  .funnel-row { display: flex; align-items: center; gap: 10px; margin-top: 10px; }
  .funnel-box { flex: 1; text-align: center; padding: 16px 8px; border-radius: var(--radius); background: var(--bg); transition: background .15s var(--ease); }
  .funnel-box:hover { background: var(--brand-light); }
  .funnel-box .fb-val { font-size: 22px; font-weight: 800; }
  .funnel-box .fb-label { font-size: 11px; color: var(--muted); margin-top: 3px; }
  .funnel-arrow { color: var(--muted); font-size: 18px; }

  table.visit-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  table.visit-table th { text-align: left; color: var(--muted); font-weight: 700; font-size: 11px; text-transform: uppercase; letter-spacing: .3px; padding: 10px; border-bottom: 1.5px solid var(--line); background: linear-gradient(180deg, #FAFBFD, #F3F5F9); }
  table.visit-table td { padding: 11px 10px; border-bottom: 1px solid var(--line); }
  table.visit-table tbody tr { transition: background .15s var(--ease); }
  table.visit-table tbody tr:hover { background: rgba(255,59,92,.045); }
  table.visit-table tr:last-child td { border-bottom: none; }
  /* Uzun ism/username tufayli jadval kengayib ketmasligi uchun: bu jadvallarda
     ustunlarga aniq o'lcham berilib, sig'maydigan matn "..." bilan qirqiladi. */
  #leads-table, #moderators-table, #subscribers-table { table-layout: fixed; }
  #leads-table td, #leads-table th, #moderators-table td, #moderators-table th,
  #subscribers-table td, #subscribers-table th { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  #leads-table th:nth-child(1), #leads-table td:nth-child(1) { width: 34px; }
  #leads-table th:nth-child(2), #leads-table td:nth-child(2) { width: 24%; white-space: normal; }
  #leads-table th:nth-child(3), #leads-table td:nth-child(3) { width: 100px; }
  #leads-table th:nth-child(4), #leads-table td:nth-child(4) { width: 90px; }
  #leads-table th:nth-child(5), #leads-table td:nth-child(5) { width: 100px; }
  #leads-table th:nth-child(6), #leads-table td:nth-child(6) { width: 140px; overflow: visible; }
  #leads-table th:nth-child(7), #leads-table td:nth-child(7) { width: 160px; overflow: visible; }
  #moderators-table th:nth-child(1), #moderators-table td:nth-child(1) { width: 24%; white-space: normal; }
  #moderators-table th:nth-child(6), #moderators-table td:nth-child(6) { width: 110px; }
  #moderators-table th:nth-child(7), #moderators-table td:nth-child(7) { width: 150px; overflow: visible; }
  #subscribers-table th:nth-child(1), #subscribers-table td:nth-child(1) { width: 26%; white-space: normal; }
  #subscribers-table th:nth-child(5), #subscribers-table td:nth-child(5) { width: 120px; overflow: visible; }
  .device-chip { padding: 3px 10px; border-radius: var(--radius-pill); font-size: 11px; font-weight: 700; }
  .device-chip.Mobil { background: #E8F1FE; color: #2563EB; }
  .device-chip.Kompyuter { background: #E7F6EC; color: #16A34A; }
  .device-chip.Planshet { background: #F3E8FE; color: #9333EA; }
  .device-chip.Bot { background: #FEF3E2; color: #D97706; }
  .table-scroll { overflow-x: auto; }

  .bars-list { display: flex; flex-direction: column; gap: 10px; }
  .bar-row { display: flex; align-items: center; gap: 10px; }
  .bar-row .bl { font-size: 12.5px; font-weight: 600; width: 110px; flex-shrink: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .bar-row .bt { flex: 1; height: 8px; background: var(--bg); border-radius: 4px; overflow: hidden; }
  .bar-row .bt .fill { height: 100%; background: var(--brand-grad); border-radius: 4px; transition: width .4s var(--ease); }
  .bar-row .bv { font-size: 12px; font-weight: 700; color: var(--muted); width: 30px; text-align: right; flex-shrink: 0; }
  .sr-card { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-lg); padding: 18px; margin-bottom: 10px; box-shadow: var(--shadow-xs); transition: box-shadow .18s var(--ease); }
  .sr-card:hover { box-shadow: var(--shadow); }
  .sr-top { display: flex; justify-content: space-between; align-items: start; gap: 10px; margin-bottom: 8px; }
  .sr-name { font-weight: 700; font-size: 14px; }
  .sr-meta { font-size: 12.5px; color: var(--muted); margin-bottom: 10px; line-height: 1.6; }
  .sr-actions { display: flex; gap: 8px; }
  .sr-actions button { flex: 1; padding: 9px; border-radius: 9px; border: 1px solid var(--line); background: #fff; font-size: 12.5px; font-weight: 700; cursor: pointer; transition: transform .12s var(--ease), background .15s var(--ease); }
  .sr-actions button:hover { transform: translateY(-1px); }
  .sr-actions button.approve { background: #16A34A; color: #fff; border: none; box-shadow: 0 4px 12px rgba(22,163,74,.28); }
  .sr-actions button.reject { color: #DC2626; border-color: #FCA5A5; }
  .sr-status { font-size: 10.5px; font-weight: 800; padding: 3px 9px; border-radius: var(--radius-pill); text-transform: uppercase; letter-spacing: .3px; }
  .sr-status.yangi { background: var(--brand-light); color: var(--brand); }
  .sr-status.bogl { background: #E8F1FE; color: #2563EB; }
  .sr-status.yopiq { background: var(--bg); color: var(--muted); }
  .ai-warn-badge { background: #FFF3CD; color: #92600B; font-size: 12px; font-weight: 600; padding: 7px 11px; border-radius: 10px; margin: 8px 0; border: 1px solid #FCE7A8; }

  /* ===== ADMIN: forms, buttons, modal (Kutilmoqda/Obunachilar/Xavfli/Qidiruv/Bloklangan/Sozlamalar) ===== */
  .form-row { display: flex; flex-direction: column; gap: 5px; margin-bottom: 12px; }
  .form-row label { font-size: 12px; font-weight: 700; color: var(--ink-soft); }
  .form-row .hint { font-size: 11.5px; color: var(--muted); }
  .form-row input, .form-row textarea, .form-row select {
    padding: 10px 12px; border: 1.5px solid var(--line); border-radius: 9px; font-size: 13.5px;
    font-family: inherit; background: #fff; color: var(--ink); transition: border-color .15s var(--ease), box-shadow .15s var(--ease);
  }
  .form-row input:focus, .form-row textarea:focus, .form-row select:focus {
    outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px rgba(255,59,92,.12);
  }
  .inline-form { display: flex; gap: 8px; flex-wrap: wrap; align-items: flex-end; }
  .inline-form .form-row { margin-bottom: 0; flex: 1; min-width: 140px; }
  .btn {
    padding: 10px 18px; border-radius: var(--radius-pill); border: none; font-weight: 700; font-size: 13px;
    cursor: pointer; white-space: nowrap; transition: transform .13s var(--ease), box-shadow .13s var(--ease), background .15s var(--ease), opacity .13s var(--ease);
  }
  .btn:hover { transform: translateY(-1px); }
  .btn:active { transform: translateY(0); }
  .btn-primary { background: var(--brand-grad); color: #fff; box-shadow: var(--shadow-brand), inset 0 1px 0 rgba(255,255,255,.22); }
  .btn-primary:hover { box-shadow: 0 10px 24px rgba(255,59,92,.38), inset 0 1px 0 rgba(255,255,255,.26); }
  .btn-secondary { background: var(--bg); color: var(--ink); border: 1.5px solid var(--line); }
  .btn-secondary:hover { background: #EDF0F5; }
  .btn-danger { background: #FDEDEB; color: #C0362C; }
  .btn-danger:hover { background: #FBDEDA; }
  .btn-ghost { background: transparent; color: var(--brand); border: 1.5px solid var(--brand-light); }
  .btn-ghost:hover { background: var(--brand-light); }
  .btn:disabled { opacity: .5; cursor: default; transform: none !important; box-shadow: none !important; }
  .photo-thumbs { display: flex; gap: 6px; flex-wrap: wrap; margin: 8px 0; }
  .photo-thumbs img { width: 68px; height: 68px; object-fit: cover; border-radius: 9px; border: 1px solid var(--line); }
  .risk-score { font-weight: 800; }
  .risk-score.hi { color: #C0362C; }
  .risk-score.mid { color: #D97706; }
  .risk-score.lo { color: var(--ink-soft); }
  .settings-card { display: flex; justify-content: space-between; align-items: center; gap: 14px; padding: 14px 16px; background: var(--bg); border-radius: var(--radius); margin-bottom: 10px; flex-wrap: wrap; transition: background .15s var(--ease); }
  .settings-card:hover { background: #EEF1F6; }
  .settings-card .sc-label { font-weight: 700; font-size: 13.5px; }
  .settings-card .sc-hint { font-size: 11.5px; color: var(--muted); margin-top: 2px; }
  .settings-card .sc-value { display: flex; align-items: center; gap: 8px; }
  .toggle-btn { width: 44px; height: 25px; border-radius: var(--radius-pill); border: none; cursor: pointer; position: relative; background: #D7DCE6; transition: background .2s var(--ease); }
  .toggle-btn.on { background: linear-gradient(135deg, #22C55E, #16A34A); }
  .toggle-btn::after { content: ''; position: absolute; top: 2.5px; left: 2.5px; width: 20px; height: 20px; border-radius: 50%; background: #fff; box-shadow: 0 1px 3px rgba(0,0,0,.25); transition: left .2s var(--ease); }
  .toggle-btn.on::after { left: 21.5px; }
  /* Sozlamalar guruhlari (yopiladigan bo'limlar) - 26 ta sozlama bitta
     uzun ro'yxatda emas, mavzu bo'yicha yig'ilgan holda ko'rinadi. */
  .settings-group { border: 1px solid var(--line); border-radius: var(--radius-lg); margin-bottom: 12px; overflow: hidden; }
  .settings-group summary { list-style: none; cursor: pointer; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 14px 16px; font-weight: 800; font-size: 14px; background: var(--bg); user-select: none; }
  .settings-group summary::-webkit-details-marker { display: none; }
  .settings-group summary .sg-count { font-size: 11.5px; font-weight: 700; color: var(--muted); background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-pill); padding: 2px 10px; }
  .settings-group summary .sg-arrow { color: var(--muted); font-size: 12px; transition: transform .2s var(--ease); margin-left: auto; }
  .settings-group[open] summary .sg-arrow { transform: rotate(90deg); }
  .settings-group .settings-group-body { padding: 10px 14px 14px; }
  .settings-group .settings-card { margin-bottom: 8px; }
  .settings-group .settings-card:last-child { margin-bottom: 0; }
  .modal-overlay { position: fixed; inset: 0; background: rgba(16,16,22,.62); backdrop-filter: blur(6px); z-index: 500; display: flex; align-items: center; justify-content: center; padding: 18px; animation: fadein .18s var(--ease); }
  .modal-box { background: #fff; border-radius: var(--radius-lg); padding: 24px; max-width: 440px; width: 100%; max-height: 86vh; overflow-y: auto; box-shadow: 0 26px 64px rgba(16,24,38,.28), 0 2px 8px rgba(16,24,38,.08); border: 1px solid rgba(255,255,255,.6); animation: modalpop .2s var(--ease); }
  @keyframes modalpop { from { opacity: 0; transform: scale(.96) translateY(6px); } to { opacity: 1; transform: scale(1) translateY(0); } }
  .modal-box h3 { font-size: 17.5px; margin-bottom: 14px; font-weight: 800; letter-spacing: -.2px; }
  .modal-close { float: right; background: var(--bg); border: none; border-radius: 8px; width: 28px; height: 28px; cursor: pointer; font-size: 15px; transition: background .15s var(--ease); }
  .modal-close:hover { background: var(--line); }
  .uc-row { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid var(--line); font-size: 13px; }
  .uc-row:last-of-type { border-bottom: none; }
  .uc-row .uc-k { color: var(--muted); }
  .uc-row .uc-v { font-weight: 700; text-align: right; }
  .uc-reasons { font-size: 12px; color: var(--muted); margin: 6px 0 10px; padding-left: 16px; }
  .uc-actions { display: flex; gap: 8px; margin-top: 14px; flex-wrap: wrap; }
  .uc-actions .btn { flex: 1; }
  .search-result { display: flex; justify-content: space-between; align-items: center; padding: 11px 13px; background: var(--bg); border-radius: var(--radius); margin-bottom: 8px; cursor: pointer; transition: background .15s var(--ease), transform .12s var(--ease); }
  .search-result:hover { background: var(--brand-light); transform: translateX(2px); }
</style>
</head>
<body>

<div id="sidebar">
  <div class="side-brand"><img src="/logo.png" alt="logo"> Ijaraga Uylar</div>
  <nav class="side-nav">
    <div class="side-group-label">Analitika</div>
    <a data-tab="overview" class="active"><span class="icon">\U0001F4CA</span> Umumiy</a>
    <a data-tab="visitors"><span class="icon">\U0001F465</span> Tashriflar</a>
    <a data-tab="mapview"><span class="icon">\U0001F5FA</span> Xarita</a>
    <a data-tab="market"><span class="icon">\U0001F4C8</span> Bozor tahlili</a>

    <div class="side-group-label">Moderatsiya</div>
    <a data-tab="pending"><span class="icon">\U0001F553</span> Kutilmoqda <span id="pending-badge" class="side-badge"></span></a>
    <a data-tab="inquiries"><span class="icon">\U0001F4E9</span> So'rovlar <span id="inquiries-badge" class="side-badge"></span></a>
    <a data-tab="support"><span class="icon">\U0001F4AC</span> Qo'llab-quvvatlash <span id="support-badge" class="side-badge"></span></a>

    <div class="side-group-label">Foydalanuvchilar</div>
    <a data-tab="subscribers"><span class="icon">\U0001F4B3</span> Obunachilar</a>
    <a data-tab="leads"><span class="icon">\U0001F465</span> Mijozlar bilan ishlash <span id="leads-badge" class="side-badge"></span></a>
    <a data-tab="flagged"><span class="icon">\U0001F6A8</span> Xavfli <span id="flagged-badge" class="side-badge"></span></a>
    <a data-tab="usersearch"><span class="icon">\U0001F50D</span> Qidiruv</a>
    <a data-tab="moderators"><span class="icon">\U0001F46E</span> Moderatorlar</a>

    <div class="side-group-label">Tizim</div>
    <a data-tab="blocked"><span class="icon">\U0001F6AB</span> Bloklangan</a>
    <a data-tab="districts"><span class="icon">\U0001F5FA</span> Tuman kalit so'zlari</a>
    <a data-tab="settings"><span class="icon">⚙️</span> Sozlamalar</a>
  </nav>
  <div class="side-live"><span class="pulse-dot"></span> Jonli holat</div>
</div>

<div id="content">

  <div id="tab-overview" class="tab-page active">
    <div class="page-head"><h1>\U0001F4CA Umumiy ko'rinish</h1></div>

    <div class="panel" style="margin-bottom:16px;">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
        <div>
          <h2 id="period-stats-label">\U0001F4CA Davr statistikasi</h2>
          <div class="panel-sub" id="period-stats-sublabel"></div>
        </div>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          <button class="btn btn-primary period-btn" data-period="daily" onclick="loadPeriodStats('daily')">Kunlik</button>
          <button class="btn btn-secondary period-btn" data-period="weekly" onclick="loadPeriodStats('weekly')">Haftalik</button>
          <button class="btn btn-secondary period-btn" data-period="monthly" onclick="loadPeriodStats('monthly')">Oylik</button>
          <button class="btn btn-secondary period-btn" data-period="yearly" onclick="loadPeriodStats('yearly')">Yillik</button>
        </div>
      </div>
      <div class="kpi-grid" id="period-kpi-grid" style="margin-top:16px;"><div class="empty-note">Yuklanmoqda...</div></div>
    </div>

    <div class="kpi-grid" id="kpi-main"><div class="empty-note">Yuklanmoqda...</div></div>
    <div class="kpi-grid" id="kpi-secondary"></div>
    <div class="charts-grid">
      <div class="panel">
        <h2>\U0001F4B5 Oylik daromad tendensiyasi</h2>
        <div class="panel-sub">So'nggi 6 oy — e'lon va Limit daromadi</div>
        <div class="chart-box"><canvas id="revenueChart"></canvas></div>
      </div>
      <div class="panel">
        <h2>\U0001F4DD E'lonlar o'sishi</h2>
        <div class="panel-sub">So'nggi 30 kun</div>
        <div class="chart-box"><canvas id="listingsChart"></canvas></div>
      </div>
      <div class="panel">
        <h2>\U0001F513 Limit sotib olishlar</h2>
        <div class="panel-sub">So'nggi 30 kun</div>
        <div class="chart-box"><canvas id="subsChart"></canvas></div>
      </div>
      <div class="panel">
        <h2>\U0001F5FA Xarita orqali qiziqish</h2>
        <div class="panel-sub">Xaritadan e'longa o'tish jarayoni</div>
        <div class="funnel-row" id="funnel-row"></div>
        <div style="margin-top:16px;">
          <div style="font-size:12px;color:var(--muted);font-weight:700;margin-bottom:8px;">TOP 5 — eng ko'p qiziqish</div>
          <div class="top-list" id="top-clicked"><div class="empty-note">Ma'lumot yo'q</div></div>
        </div>
      </div>
      <div class="panel">
        <h2>\U0001F3F7️ Ijara turi bo'yicha</h2>
        <div class="panel-sub">Hozirgi faol e'lonlar</div>
        <div id="rt-bars" class="bars-list"></div>
      </div>
      <div class="panel">
        <h2>\U0001F4CD Tuman bo'yicha (TOP 8)</h2>
        <div class="panel-sub">Hozirgi faol e'lonlar</div>
        <div id="district-bars" class="bars-list"></div>
      </div>
      <div class="panel">
        <h2>\U0001F3F7️ Toifa va manba bo'yicha</h2>
        <div class="panel-sub">Toifa: hozirgi faol e'lonlar &middot; Manba: so'nggi 30 kun</div>
        <div id="cat-bars" class="bars-list" style="margin-bottom:14px;"></div>
        <div class="funnel-row" id="source-row"></div>
      </div>
      <div class="panel">
        <h2>\U0001F310 Sayt orqali ro'yxatdan o'tish</h2>
        <div class="panel-sub">Telegram Login orqali saytdan kirgan foydalanuvchilar &middot; jami</div>
        <div class="funnel-row" id="site-signup-row"></div>
      </div>
      <div class="panel">
        <h2>\U0001F510 Ro'yxatdan o'tish usuli</h2>
        <div class="panel-sub">Barcha foydalanuvchilar: qaysi usulda kirgan &middot; jami</div>
        <div class="funnel-row" id="signup-method-row"></div>
      </div>
    </div>
  </div>

  <div id="tab-visitors" class="tab-page">
    <div class="page-head"><h1>\U0001F465 Sayt tashriflari</h1></div>
    <div class="kpi-grid" id="kpi-visits"></div>
    <div class="charts-grid">
      <div class="panel">
        <h2>\U0001F4C8 So'nggi 14 kunlik tashriflar</h2>
        <div class="panel-sub">Har kungi umumiy sahifa ko'rishlar</div>
        <div class="chart-box"><canvas id="visitsChart"></canvas></div>
      </div>
      <div class="panel">
        <h2>\U0001F4F1 Qurilmalar va davlatlar</h2>
        <div class="panel-sub">So'nggi 7 kun</div>
        <div id="device-bars" class="bars-list" style="margin-bottom:18px;"></div>
        <div id="country-bars" class="bars-list"></div>
      </div>
    </div>
    <div class="panel" style="margin-bottom:16px;">
      <h2>\U0001F4C4 Eng ko'p ko'rilgan sahifalar</h2>
      <div class="panel-sub">So'nggi 7 kun</div>
      <div id="pages-bars" class="bars-list" style="margin-top:14px;"></div>
    </div>
    <div class="panel">
      <h2>\U0001F553 So'nggi tashriflar</h2>
      <div class="panel-sub">Oxirgi 30 ta kirish (jonli)</div>
      <div class="table-scroll">
        <table class="visit-table" id="visits-table">
          <thead><tr><th>Vaqt</th><th>Sahifa</th><th>Davlat/Shahar</th><th>Qurilma</th><th>Brauzer</th></tr></thead>
          <tbody><tr><td colspan="5" class="empty-note">Yuklanmoqda...</td></tr></tbody>
        </table>
      </div>
    </div>
  </div>

  <div id="tab-pending" class="tab-page">
    <div class="page-head"><h1>\U0001F553 Kutilmoqda</h1></div>
    <div class="panel-sub" style="margin-bottom:16px;">Yangi e'lon va Limit (obuna) so'rovlari — tasdiqlansa e'lon kanalga joylanadi</div>
    <div class="panel" style="margin-bottom:16px;">
      <h2>\U0001F4DD E'lon so'rovlari</h2>
      <div class="panel-sub">Tasdiqlash — kanalga darhol post qilinadi</div>
      <div id="pending-listings-list" style="margin-top:12px;"><div class="empty-note">Yuklanmoqda...</div></div>
    </div>
    <div class="panel">
      <h2>\U0001F4B3 Limit (obuna) so'rovlari</h2>
      <div id="pending-subs-list" style="margin-top:12px;"><div class="empty-note">Yuklanmoqda...</div></div>
    </div>
  </div>

  <div id="tab-inquiries" class="tab-page">
    <div class="page-head"><h1>\U0001F4E9 Saytdan kelgan so\'rovlar</h1></div>
    <div class="panel-sub" style="margin-bottom:16px;">Foydalanuvchilar veb-saytdan e\'lon egalariga yuborgan so\'rovlar</div>
    <div id="inquiries-list"><div class="empty-note">Yuklanmoqda...</div></div>
  </div>

  <div id="tab-moderators" class="tab-page">
    <div class="page-head"><h1>\U0001F46E Moderatorlar nazorati</h1></div>
    <div class="panel-sub" style="margin-bottom:16px;">Har bir moderator qancha e'lon joylagani, nechtasi tasdiqlangani/rad etilgani — bot ichida moderator faqat o'zinikini ko'radi, bu yerda siz barchasini bir joyda ko'rasiz</div>
    <div class="panel" style="margin-bottom:16px;">
      <div class="table-scroll">
        <table class="visit-table" id="moderators-table">
          <thead><tr><th>Moderator</th><th>Qo'shilgan</th><th>Jami e'lon</th><th>Tasdiqlangan</th><th>Rad etilgan</th><th>So'nggi faollik</th><th></th></tr></thead>
          <tbody><tr><td colspan="7" class="empty-note">Yuklanmoqda...</td></tr></tbody>
        </table>
      </div>
    </div>
    <div class="panel" style="margin-bottom:16px;">
      <h2>➕ Moderator qo'shish</h2>
      <div class="panel-sub">Moderator e'lonlarni tasdiqlash/rad etish huquqiga ega, admin sozlamalariga kira olmaydi. \U0001F31F Super moderator - bundan tashqari, to'lov cheklarini (Limit so'rovlarini) ham tasdiqlay/rad eta oladi</div>
      <div class="inline-form" style="margin-top:12px;">
        <div class="form-row"><label>Telegram user_id</label><input id="mod-add-input" type="text" placeholder="Masalan: 123456789"></div>
        <button class="btn btn-primary" onclick="addModeratorAction()">Qo'shish</button>
      </div>
    </div>
    <div class="panel">
      <h2>\U0001F451 Qo'shimcha adminlar</h2>
      <div class="panel-sub">To'liq admin huquqiga ega (sozlamalar, moderatorlar, bloklash va h.k.)</div>
      <div class="inline-form" style="margin-top:12px;">
        <div class="form-row"><label>Telegram user_id</label><input id="admin-add-input" type="text" placeholder="Masalan: 123456789"></div>
        <button class="btn btn-primary" onclick="addExtraAdminAction()">Qo'shish</button>
      </div>
      <div id="extra-admins-list" style="margin-top:14px;"></div>
    </div>
  </div>

  <div id="tab-subscribers" class="tab-page">
    <div class="page-head"><h1>\U0001F4B3 Obunachilar</h1></div>
    <div class="panel-sub" style="margin-bottom:16px;">Hozir faol Limit egalari</div>
    <div class="panel">
      <div class="table-scroll">
        <table class="visit-table" id="subscribers-table">
          <thead><tr><th>Foydalanuvchi</th><th>user_id</th><th>Telefon</th><th>Muddati</th><th></th></tr></thead>
          <tbody><tr><td colspan="5" class="empty-note">Yuklanmoqda...</td></tr></tbody>
        </table>
      </div>
    </div>
  </div>

  <div id="tab-leads" class="tab-page">
    <div class="page-head"><h1>\U0001F465 Mijozlar bilan ishlash</h1></div>
    <div class="panel-sub" style="margin-bottom:16px;">"Uy egasi raqami"ni ko'rishga urinib, lekin hali bitta ham Limit sotib olmagan foydalanuvchilar — ularga murojaat qiling, yozgan javoblarini shu yerdan ko'ring va suhbatni davom ettiring</div>

    <div class="panel" style="margin-bottom:16px;">
      <div class="form-row"><label>Xabar matni (quyida tanlangan HAR BIR foydalanuvchiga bot orqali shaxsiy xabar sifatida boradi)</label>
        <textarea id="leads-message" rows="7" style="width:100%;resize:vertical;font:inherit;padding:10px;border-radius:10px;border:1px solid var(--line);">Salom! \U0001F44B Men Ijaraga Uylar admini.

Ko'rdimki, uy egasi raqamini ko'rmoqchi bo'lgansiz, lekin Limit yo'q ekan. Hozir ko'plab odamlar shu Limitdan foydalanib, ishonchli uy topmoqda.

To'lov juda oddiy: chekni yuborasiz, 1-2 daqiqada tasdiqlanadi va darhol barcha raqamlarga kirish ochiladi. Agar biror sababga ko'ra chek tasdiqlanmasa - pulingiz darhol to'liq qaytariladi, bu kafolat. \U0001F512

Savolingiz bo'lsa, menga shu yerda yozavering!</textarea>
      </div>
      <div style="display:flex;align-items:center;gap:12px;margin-top:12px;flex-wrap:wrap;">
        <button class="btn btn-primary" id="leads-send-btn" onclick="sendLeadsMessage()" disabled>\U0001F4E9 Tanlanganlarga yuborish (<span id="leads-selected-count">0</span>)</button>
        <span id="leads-send-status" style="font-size:12.5px;color:var(--muted);"></span>
      </div>
    </div>

    <div class="panel">
      <div class="table-scroll">
        <table class="visit-table" id="leads-table">
          <thead><tr>
            <th><input type="checkbox" id="leads-select-all" onchange="toggleAllLeads(this)"></th>
            <th>Foydalanuvchi</th><th>user_id</th><th>Necha marta urindi</th><th>Oxirgi urinish</th><th>Holat</th><th></th>
          </tr></thead>
          <tbody><tr><td colspan="7" class="empty-note">Yuklanmoqda...</td></tr></tbody>
        </table>
      </div>
    </div>
  </div>

  <div id="lead-chat-modal"></div>

  <div id="tab-flagged" class="tab-page">
    <div class="page-head"><h1>\U0001F6A8 Xavfli foydalanuvchilar</h1></div>
    <div class="panel-sub" style="margin-bottom:16px;">Shubhali faollik bo'yicha xavf balli hisoblangan foydalanuvchilar — ismga bosib batafsil ko'ring</div>
    <div id="flagged-list"><div class="empty-note">Yuklanmoqda...</div></div>
  </div>

  <div id="tab-usersearch" class="tab-page">
    <div class="page-head"><h1>\U0001F50D Foydalanuvchi qidirish</h1></div>
    <div class="panel" style="margin-bottom:16px;">
      <div class="inline-form">
        <div class="form-row"><label>user_id, username yoki ism</label><input id="usersearch-q" type="text" placeholder="Masalan: 123456789 yoki Aziz"></div>
        <button class="btn btn-primary" onclick="runUserSearch()">Qidirish</button>
      </div>
    </div>
    <div id="usersearch-results"></div>
  </div>

  <div id="tab-blocked" class="tab-page">
    <div class="page-head"><h1>\U0001F6AB Bloklangan raqamlar</h1></div>
    <div class="panel-sub" style="margin-bottom:16px;">Bu raqamlardan yangi e'lon/to'lov kelsa, moderatorlarga ogohlantirish ko'rsatiladi - avtomatik rad etilmaydi, har doim qo'lda tekshiriladi</div>
    <div class="panel" style="margin-bottom:16px;">
      <div class="inline-form">
        <div class="form-row"><label>Telefon raqami</label><input id="block-phone-input" type="text" placeholder="+998901234567"></div>
        <div class="form-row"><label>Sababi</label><input id="block-reason-input" type="text" placeholder="Masalan: yolg'on e'lon"></div>
        <button class="btn btn-primary" onclick="addBlockedPhone()">\U0001F6AB Bloklash</button>
      </div>
    </div>
    <div class="panel">
      <div class="table-scroll">
        <table class="visit-table" id="blocked-table">
          <thead><tr><th>Telefon raqami</th><th>Sababi</th><th>Qachon</th><th></th></tr></thead>
          <tbody><tr><td colspan="4" class="empty-note">Yuklanmoqda...</td></tr></tbody>
        </table>
      </div>
    </div>
  </div>

  <div id="tab-districts" class="tab-page">
    <div class="page-head"><h1>\U0001F5FA Tuman kalit so'zlari</h1></div>
    <div class="panel-sub" style="margin-bottom:16px;">Mahalla/mavze/mashxur joy nomlarini ("Darxon" -> Sergeli) tumanlarga biriktiring - "Tezkor e'lon" (bot) bunday so'zlarni matndan avtomatik tanib oladi, sayt tuman filtri ham ularni hisobga oladi</div>
    <div class="panel" style="margin-bottom:16px;">
      <h2>\U00002795 Yangi kalit so'z qo'shish</h2>
      <div class="inline-form" style="margin-top:12px;">
        <div class="form-row"><label>Tuman</label>
          <select id="distalias-district-select"></select>
        </div>
        <div class="form-row"><label>Kalit so'z(lar) - vergul bilan bir nechtasi</label>
          <input id="distalias-add-input" type="text" placeholder="Masalan: Darxon, Yangi Darxon">
        </div>
        <button class="btn btn-primary" onclick="addDistrictAliasAction()">Qo'shish</button>
      </div>
    </div>
    <div class="panel">
      <div class="table-scroll">
        <table class="visit-table" id="district-aliases-table">
          <thead><tr><th>Tuman</th><th>Kalit so'z</th><th>Qo'shilgan</th><th></th></tr></thead>
          <tbody><tr><td colspan="4" class="empty-note">Yuklanmoqda...</td></tr></tbody>
        </table>
      </div>
    </div>
  </div>

  <div id="tab-settings" class="tab-page">
    <div class="page-head"><h1>⚙️ Sozlamalar</h1></div>
    <div class="panel-sub" style="margin-bottom:16px;">O'zgarish darhol, botni qayta ishga tushirmasdan, hamma joyda kuchga kiradi</div>
    <div class="panel" style="margin-bottom:16px;" id="settings-list"><div class="empty-note">Yuklanmoqda...</div></div>
    <div class="panel" style="margin-bottom:16px;">
      <h2>\U0001F916 AI xarajati (so'nggi 30 kun)</h2>
      <div class="panel-sub">Faqat «AI yordamchi funksiyalar» yoqilgan bo'lsa hisoblanadi</div>
      <div id="ai-usage-stats" style="margin-top:12px;"><div class="empty-note">Yuklanmoqda...</div></div>
    </div>
    <div class="panel">
      <h2>\U0001F4E2 Barcha foydalanuvchilarga xabar yuborish</h2>
      <div class="panel-sub">Kabinetdagi «Bildirishnomalar» bo'limida ko'rinadi</div>
      <div class="form-row" style="margin-top:12px;"><label>Sarlavha</label><input id="broadcast-title" type="text" maxlength="120"></div>
      <div class="form-row"><label>Matn</label><textarea id="broadcast-body" rows="3" maxlength="1000"></textarea></div>
      <button class="btn btn-primary" onclick="sendBroadcast()">Yuborish</button>
    </div>
    <div class="panel" style="margin-top:16px;">
      <h2>\U0001F4E2 Kanalga to'g'ridan-to'g'ri post yuborish</h2>
      <div class="panel-sub">Muhim e'lon/ogohlantirishlar uchun - moderatsiya navbatidan tashqari, darhol kanalga chiqadi</div>
      <div class="form-row" style="margin-top:12px;"><label>Matn (HTML formatlashga ruxsat: &lt;b&gt;, &lt;i&gt;)</label><textarea id="channelpost-text" rows="4" maxlength="4000"></textarea></div>
      <div class="form-row"><label>Rasm (ixtiyoriy)</label><input id="channelpost-photo" type="file" accept="image/*"></div>
      <button class="btn btn-primary" onclick="sendChannelPost()">\U0001F4E2 Kanalga yuborish</button>
      <div id="channelpost-result" style="margin-top:10px;font-size:13px;"></div>
    </div>
  </div>

  <div id="tab-support" class="tab-page">
    <div class="page-head"><h1>\U0001F4AC Qo'llab-quvvatlash so'rovlari</h1></div>
    <div class="panel-sub" style="margin-bottom:16px;">Shaxsiy kabinetdan yuborilgan so'rovlar</div>
    <div id="support-list"><div class="empty-note">Yuklanmoqda...</div></div>
  </div>

  <div id="tab-mapview" class="tab-page">
    <div class="page-head"><h1>\U0001F5FA Faol e'lonlar xaritasi</h1></div>
    <div class="panel"><div id="map"></div></div>
  </div>

  <div id="tab-market" class="tab-page">
    <div class="page-head">
      <h1>\U0001F4C8 Bozor tahlili</h1>
    </div>
    <div class="panel-sub" style="margin-bottom:16px;">Avvalgi kunlarda yig'ilgan dollar kursi va tuman narx dinamikasi (tarixiy ma'lumot - avtomatik yangilanish o'chirilgan).</div>
    <div class="charts-grid">
      <div class="panel">
        <h2>\U0001F4B1 Dollar kursi (so'mda)</h2>
        <div class="panel-sub">So'nggi 90 kun</div>
        <div class="chart-box"><canvas id="usdRateChart"></canvas></div>
      </div>
      <div class="panel">
        <h2>\U0001F3D8 Tuman o'rtacha narxi</h2>
        <div class="panel-sub">
          <select id="market-district-select" style="margin-right:8px;"></select>
          so'mda, so'nggi 90 kun
        </div>
        <div class="chart-box"><canvas id="districtPriceChart"></canvas></div>
      </div>
    </div>
    <div class="panel" style="margin-top:16px;">
      <h2>\U0001F916 AI bozor tahlili</h2>
      <div class="panel-sub">Tanlangan tuman va dollar kursi tarixidan qisqa AI tahlili (talab bo'yicha, avtomatik emas)</div>
      <button class="btn btn-primary" style="margin-top:10px;" onclick="runMarketAnalysis()">Tahlil qil</button>
      <div id="market-analysis-result" style="margin-top:12px;"></div>
    </div>
    <div class="panel" style="margin-top:16px;">
      <h2>\U0001F4E4 Ma'lumotlarni yuklab olish</h2>
      <div class="panel-sub">CSV formatida - tahlil yoki hisobot uchun</div>
      <div style="margin-top:10px;display:flex;gap:10px;flex-wrap:wrap;">
        <a class="btn btn-secondary" href="/api/admin/export/usd-rate-history.csv">Dollar kursi tarixi (CSV)</a>
        <a class="btn btn-secondary" href="/api/admin/export/district-price-history.csv">Tuman narx tarixi (CSV)</a>
      </div>
    </div>
  </div>

  <div id="user-card-modal"></div>

</div>

<script>
document.querySelectorAll('.side-nav a').forEach(a => {
  a.addEventListener('click', () => {
    document.querySelectorAll('.side-nav a').forEach(x => x.classList.remove('active'));
    document.querySelectorAll('.tab-page').forEach(x => x.classList.remove('active'));
    a.classList.add('active');
    document.getElementById('tab-' + a.dataset.tab).classList.add('active');
    if (a.dataset.tab === 'mapview' && !window._mapLoaded) { loadMap(); window._mapLoaded = true; }
    if (a.dataset.tab === 'market' && !window._marketLoaded) { loadMarketTab(); window._marketLoaded = true; }
  });
});

function fmtMoney(n) {
  if (n >= 1000000) return (n/1000000).toFixed(1) + 'M';
  if (n >= 1000) return (n/1000).toFixed(0) + 'k';
  return String(n);
}
function trendBadge(pct) {
  if (pct === null || pct === undefined) return '';
  if (pct > 0) return `<span class="trend up">\u2191 ${pct}%</span>`;
  if (pct < 0) return `<span class="trend down">\u2193 ${Math.abs(pct)}%</span>`;
  return `<span class="trend flat">\u2192 0%</span>`;
}
function periodTrendHtml(oldVal, newVal) {
  if (oldVal === 0 && newVal === 0) return `<span class="trend flat">o'zgarishsiz</span>`;
  if (oldVal === 0) return `<span class="trend up">\U0001F195 yangi</span>`;
  return trendBadge(Math.round((newVal - oldVal) / oldVal * 100));
}

async function loadPeriodStats(period) {
  document.querySelectorAll('.period-btn').forEach(b => {
    const active = b.dataset.period === period;
    b.classList.toggle('btn-primary', active);
    b.classList.toggle('btn-secondary', !active);
  });
  const res = await fetch(`/api/admin/period-stats?period=${period}`);
  const s = await res.json();
  document.getElementById('period-stats-label').textContent = `\U0001F4CA Davr statistikasi — ${s.label}`;
  document.getElementById('period-stats-sublabel').textContent = s.prev_label;
  const c = s.current, p = s.previous;
  const revenueCur = c.listings_income + c.subs_income;
  const revenuePrev = p.listings_income + p.subs_income;
  document.getElementById('period-kpi-grid').innerHTML = `
    <div class="kpi-card"><div class="icon-badge icon-blue">\U0001F465</div><div class="label">Yangi foydalanuvchilar</div><div class="value">${s.new_users}</div>${periodTrendHtml(s.new_users_prev, s.new_users)}</div>
    <div class="kpi-card"><div class="icon-badge icon-green">\U0001F4DD</div><div class="label">Yangi e'lonlar</div><div class="value">${c.listings_total}</div>${periodTrendHtml(p.listings_total, c.listings_total)}<div style="font-size:11px;color:var(--muted);margin-top:8px;">✅ ${c.listings_approved} · ❌ ${c.listings_rejected} · ⏱ ${c.listings_pending}</div></div>
    <div class="kpi-card"><div class="icon-badge icon-pink">\U0001F4B0</div><div class="label">Jami tushum</div><div class="value">${fmtMoney(revenueCur)}</div>${periodTrendHtml(revenuePrev, revenueCur)}<div style="font-size:11px;color:var(--muted);margin-top:4px;">so'm</div></div>
    <div class="kpi-card"><div class="icon-badge icon-purple">\U0001F4B3</div><div class="label">Yangi Limit sotib olishlar</div><div class="value">${c.subs_total}</div>${periodTrendHtml(p.subs_total, c.subs_total)}<div style="font-size:11px;color:var(--muted);margin-top:8px;">${c.subs_approved} tasdiqlangan</div></div>
  `;
}

function barsHtml(items, keyField, maxItems) {
  const top = items.slice(0, maxItems || 6);
  const max = Math.max(...top.map(i => i.c), 1);
  return top.map(i => `
    <div class="bar-row">
      <div class="bl">${i[keyField]}</div>
      <div class="bt"><div class="fill" style="width:${(i.c/max*100)}%"></div></div>
      <div class="bv">${i.c}</div>
    </div>`).join('') || `<div class="empty-note">Ma'lumot yo'q</div>`;
}

let statsCache = null;

async function loadStats() {
  const res = await fetch('/api/stats');
  const s = await res.json();
  statsCache = s;

  document.getElementById('kpi-main').innerHTML = `
    <div class="kpi-card"><div class="icon-badge icon-blue">\U0001F465</div><div class="label">Jami foydalanuvchilar</div><div class="value">${s.total_users}</div>${trendBadge(s.new_users_week_change)}</div>
    <div class="kpi-card"><div class="icon-badge icon-green">\U0001F3E0</div><div class="label">Faol e'lonlar</div><div class="value">${s.active_listings}</div><div style="font-size:12px;color:var(--muted);margin-top:8px;">${s.pending_listings} kutilmoqda</div></div>
    <div class="kpi-card"><div class="icon-badge icon-purple">\U0001F513</div><div class="label">Faol Limit egalari</div><div class="value">${s.active_subscribers}</div></div>
    <div class="kpi-card"><div class="icon-badge icon-pink">\U0001F4B0</div><div class="label">Bu oy jami tushum</div><div class="value">${fmtMoney(s.revenue_month_total)}</div><div style="font-size:11px;color:var(--muted);margin-top:4px;">so'm</div></div>
  `;
  document.getElementById('kpi-secondary').innerHTML = `
    <div class="kpi-card"><div class="icon-badge icon-green">\U0001F4DD</div><div class="label">E'lon daromadi (oy)</div><div class="value">${fmtMoney(s.revenue_month_listings)}</div>${trendBadge(s.revenue_month_listings_change)}</div>
    <div class="kpi-card"><div class="icon-badge icon-purple">\U0001F4B3</div><div class="label">Limit daromadi (oy)</div><div class="value">${fmtMoney(s.revenue_month_subs)}</div>${trendBadge(s.revenue_month_subs_change)}</div>
    <div class="kpi-card"><div class="icon-badge icon-blue">\U0001F4CD</div><div class="label">Joylashuvli e'lonlar</div><div class="value">${s.listings_with_location}</div></div>
    <div class="kpi-card"><div class="icon-badge icon-orange">\U0001F5FA</div><div class="label">Xarita ko'rishlar (oy)</div><div class="value">${s.map_stats.views_month}</div><div style="font-size:12px;color:var(--muted);margin-top:8px;">${s.map_stats.clicks_month} ta bosish</div></div>
  `;
  document.getElementById('funnel-row').innerHTML = `
    <div class="funnel-box"><div class="fb-val">${s.map_stats.total_views}</div><div class="fb-label">Xarita ochilgan</div></div>
    <div class="funnel-arrow">\u2192</div>
    <div class="funnel-box"><div class="fb-val">${s.map_stats.total_clicks}</div><div class="fb-label">Postga o'tilgan</div></div>
    <div class="funnel-arrow">\u2192</div>
    <div class="funnel-box"><div class="fb-val">${s.map_stats.conversion_rate}%</div><div class="fb-label">Konversiya</div></div>
  `;
  const topEl = document.getElementById('top-clicked');
  topEl.innerHTML = s.map_stats.top_clicked.length ? s.map_stats.top_clicked.map((t, i) => `
    <div class="top-item"><div class="ti-left"><div class="ti-rank">${i+1}</div><div class="ti-name">${t.manzil || 'Nomsiz'} — ${t.narx || ''}</div></div><div class="ti-clicks">${t.clicks} bosish</div></div>
  `).join('') : `<div class="empty-note">Hali bosishlar yo'q</div>`;

  document.getElementById('rt-bars').innerHTML = barsHtml(s.rental_type_breakdown, 'label', 10);
  document.getElementById('district-bars').innerHTML = barsHtml(s.district_breakdown, 'label', 8);
  document.getElementById('cat-bars').innerHTML = barsHtml(s.category_breakdown, 'label', 10);
  const srcTotal = (s.source_breakdown.bot || 0) + (s.source_breakdown.web || 0);
  const srcPct = srcTotal ? Math.round((s.source_breakdown.web / srcTotal) * 100) : 0;
  document.getElementById('source-row').innerHTML = `
    <div class="funnel-box"><div class="fb-val">${s.source_breakdown.bot || 0}</div><div class="fb-label">\U0001F916 Bot orqali</div></div>
    <div class="funnel-arrow">+</div>
    <div class="funnel-box"><div class="fb-val">${s.source_breakdown.web || 0}</div><div class="fb-label">\U0001F310 Sayt orqali</div></div>
    <div class="funnel-arrow">=</div>
    <div class="funnel-box"><div class="fb-val">${srcPct}%</div><div class="fb-label">Sayt ulushi</div></div>
  `;
  const sig = s.site_signup_stats || {total: 0, with_limit: 0, conversion_rate: 0};
  document.getElementById('site-signup-row').innerHTML = `
    <div class="funnel-box"><div class="fb-val">${sig.total}</div><div class="fb-label">\U0001F4DD Ro'yxatdan o'tgan</div></div>
    <div class="funnel-arrow">\u2192</div>
    <div class="funnel-box"><div class="fb-val">${sig.with_limit}</div><div class="fb-label">\U0001F511 Limit sotib olgan</div></div>
    <div class="funnel-arrow">\u2192</div>
    <div class="funnel-box"><div class="fb-val">${sig.conversion_rate}%</div><div class="fb-label">Konversiya</div></div>
  `;
  const sm = s.signup_source_breakdown || {bot: 0, site: 0, google: 0};
  document.getElementById('signup-method-row').innerHTML = `
    <div class="funnel-box"><div class="fb-val">${sm.bot}</div><div class="fb-label">\U0001F916 Bot (Telegram)</div></div>
    <div class="funnel-box"><div class="fb-val">${sm.site}</div><div class="fb-label">\u2708\uFE0F Sayt (Telegram)</div></div>
    <div class="funnel-box"><div class="fb-val">${sm.google}</div><div class="fb-label">\U0001F7E2 Google</div></div>
  `;

  // Tashriflar KPI
  const v = s.visit_stats;
  document.getElementById('kpi-visits').innerHTML = `
    <div class="kpi-card"><div class="icon-badge icon-pink">\U0001F441</div><div class="label">Jami tashriflar</div><div class="value">${v.total}</div></div>
    <div class="kpi-card"><div class="icon-badge icon-blue">\U0001F4C5</div><div class="label">Bugun</div><div class="value">${v.today}</div></div>
    <div class="kpi-card"><div class="icon-badge icon-green">\U0001F4C8</div><div class="label">So'nggi 7 kun</div><div class="value">${v.week}</div></div>
    <div class="kpi-card"><div class="icon-badge icon-purple">\U0001F464</div><div class="label">Noyob tashrifchi (7 kun)</div><div class="value">${v.unique_week}</div></div>
  `;
  document.getElementById('device-bars').innerHTML = '<div style="font-size:11px;color:var(--muted);font-weight:700;margin-bottom:8px;">QURILMALAR</div>' + barsHtml(v.devices, 'device');
  document.getElementById('country-bars').innerHTML = '<div style="font-size:11px;color:var(--muted);font-weight:700;margin-bottom:8px;">DAVLATLAR</div>' + barsHtml(v.countries, 'country');
  document.getElementById('pages-bars').innerHTML = barsHtml(v.top_pages, 'path', 8);

  const tbody = document.querySelector('#visits-table tbody');
  tbody.innerHTML = v.recent.length ? v.recent.map(r => `
    <tr>
      <td>${r.visited_at.slice(5,16)}</td>
      <td>${r.path}</td>
      <td>${r.city !== 'Mahalliy' ? (r.city + ', ' + r.country) : 'Mahalliy'}</td>
      <td><span class="device-chip ${r.device}">${r.device}</span></td>
      <td>${r.browser}</td>
    </tr>
  `).join('') : `<tr><td colspan="5" class="empty-note">Hali tashrif yo'q</td></tr>`;

  const gridColor = 'rgba(0,0,0,0.04)';
  const tickColor = '#717171';

  if (window._charts) window._charts.forEach(c => c.destroy());
  window._charts = [];

  window._charts.push(new Chart(document.getElementById('revenueChart'), {
    type: 'bar',
    data: { labels: s.monthly_revenue.map(d => d.month), datasets: [
      { label: "E'lon", data: s.monthly_revenue.map(d => d.listings), backgroundColor: '#FF3B5C', borderRadius: 6 },
      { label: 'Limit', data: s.monthly_revenue.map(d => d.subs), backgroundColor: '#9333EA', borderRadius: 6 }
    ]},
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { labels: { color: tickColor, font: { size: 11 } } } },
      scales: { y: { beginAtZero: true, grid: { color: gridColor }, ticks: { color: tickColor } }, x: { grid: { display: false }, ticks: { color: tickColor } } } }
  }));
  window._charts.push(new Chart(document.getElementById('listingsChart'), {
    type: 'bar',
    data: { labels: s.daily_listings.map(d => d.date), datasets: [{ label: "Yangi e'lonlar", data: s.daily_listings.map(d => d.count), backgroundColor: '#2563EB', borderRadius: 4 }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, grid: { color: gridColor }, ticks: { color: tickColor, stepSize: 1 } }, x: { grid: { display: false }, ticks: { color: tickColor, maxRotation: 0, autoSkipPadding: 12 } } } }
  }));
  window._charts.push(new Chart(document.getElementById('subsChart'), {
    type: 'line',
    data: { labels: s.daily_subs.map(d => d.date), datasets: [{ label: 'Limit', data: s.daily_subs.map(d => d.count), borderColor: '#D97706', backgroundColor: 'rgba(217,119,6,0.12)', fill: true, tension: 0.35, pointRadius: 2 }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, grid: { color: gridColor }, ticks: { color: tickColor, stepSize: 1 } }, x: { grid: { display: false }, ticks: { color: tickColor, maxRotation: 0, autoSkipPadding: 12 } } } }
  }));
  window._charts.push(new Chart(document.getElementById('visitsChart'), {
    type: 'line',
    data: { labels: v.daily.map(d => d.date), datasets: [{ label: 'Tashriflar', data: v.daily.map(d => d.count), borderColor: '#FF3B5C', backgroundColor: 'rgba(255,59,92,0.12)', fill: true, tension: 0.35, pointRadius: 2 }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, grid: { color: gridColor }, ticks: { color: tickColor, stepSize: 1 } }, x: { grid: { display: false }, ticks: { color: tickColor, maxRotation: 0, autoSkipPadding: 12 } } } }
  }));
}

async function loadMarketTab() {
  const gridColor = 'rgba(0,0,0,0.04)';
  const tickColor = '#717171';

  const distRes = await fetch('/api/admin/district-aliases');
  const distData = await distRes.json();
  const sel = document.getElementById('market-district-select');
  sel.innerHTML = distData.districts.map(d => `<option value="${d}">${d}</option>`).join('');
  sel.addEventListener('change', () => loadDistrictPriceChart(sel.value));

  const usdRows = await (await fetch('/api/admin/usd-rate-history?days=90')).json();
  if (window._marketCharts) window._marketCharts.forEach(c => c.destroy());
  window._marketCharts = [];
  window._marketCharts.push(new Chart(document.getElementById('usdRateChart'), {
    type: 'line',
    data: { labels: usdRows.map(r => r.recorded_at.slice(0,10)), datasets: [
      { label: "Dollar kursi", data: usdRows.map(r => r.rate), borderColor: '#FF3B5C', backgroundColor: 'rgba(255,59,92,0.12)', fill: true, tension: 0.35, pointRadius: 2 }
    ]},
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } },
      scales: { y: { grid: { color: gridColor }, ticks: { color: tickColor } }, x: { grid: { display: false }, ticks: { color: tickColor, maxRotation: 0, autoSkipPadding: 12 } } } }
  }));

  if (distData.districts.length) loadDistrictPriceChart(distData.districts[0]);
}

async function loadDistrictPriceChart(district) {
  const gridColor = 'rgba(0,0,0,0.04)';
  const tickColor = '#717171';
  const rows = await (await fetch(`/api/admin/district-price-history?district=${encodeURIComponent(district)}&days=90`)).json();
  if (window._marketCharts[1]) { window._marketCharts[1].destroy(); window._marketCharts.pop(); }
  window._marketCharts.push(new Chart(document.getElementById('districtPriceChart'), {
    type: 'line',
    data: { labels: rows.map(r => r.recorded_at.slice(0,10)), datasets: [
      { label: district, data: rows.map(r => r.avg_price_som), borderColor: '#2563EB', backgroundColor: 'rgba(37,99,235,0.12)', fill: true, tension: 0.35, pointRadius: 2 }
    ]},
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } },
      scales: { y: { grid: { color: gridColor }, ticks: { color: tickColor } }, x: { grid: { display: false }, ticks: { color: tickColor, maxRotation: 0, autoSkipPadding: 12 } } } }
  }));
}

async function runMarketAnalysis() {
  const district = document.getElementById('market-district-select').value;
  const resultEl = document.getElementById('market-analysis-result');
  resultEl.innerHTML = '<div class="empty-note">Tahlil qilinmoqda...</div>';
  const res = await fetch(`/api/admin/market-analysis?district=${encodeURIComponent(district)}`, { method: 'POST' });
  const data = await res.json();
  resultEl.innerHTML = data.analysis
    ? `<div style="white-space:pre-wrap;font-size:13.5px;line-height:1.6;">${data.analysis}</div>`
    : `<div class="empty-note">Tahlil uchun hali yetarli ma'lumot yo'q yoki AI o'chirilgan.</div>`;
}

async function loadPending() {
  const res = await fetch('/api/admin/pending');
  const data = await res.json();
  const badge = document.getElementById('pending-badge');
  const total = (data.listings || []).length + (data.subscriptions || []).length;
  badge.textContent = total > 0 ? total : '';

  const lEl = document.getElementById('pending-listings-list');
  lEl.innerHTML = (data.listings || []).length ? data.listings.map(l => `
    <div class="sr-card">
      <div class="sr-top">
        <div class="sr-name">${l.manzil || (l.raw_text || '').slice(0, 60) || 'Nomsiz'} — ${l.narx || ''}</div>
        <span class="sr-status yangi">#${l.id}</span>
      </div>
      ${(l.ai_scam_warning || l.receipt_warning) ? `<div class="ai-warn-badge">\U0001F916⚠️ AI ogohlantirishi: ${[l.ai_scam_warning, l.receipt_warning].filter(Boolean).join(' · ')}</div>` : ''}
      <div class="sr-meta">
        \U0001F464 ${l.full_name || 'Nomsiz'}${l.username ? ' · @' + l.username : ''}<br>
        \U0001F4DE ${l.telefon || '-'} · \U0001F553 ${l.created_at}<br>
        \U0001F3AF ${l.moljal || ''} · \U0001F6CF ${l.xona || ''}
      </div>
      <div class="photo-thumbs">${(l.photos || []).map(fid => `<img src="/photo/${fid}" loading="lazy">`).join('')}</div>
      <div class="sr-actions">
        <button class="approve" onclick="approvePendingListing(${l.id})">✅ Tasdiqlash</button>
        <button onclick="rejectPendingListing(${l.id})">❌ Rad etish</button>
      </div>
    </div>
  `).join('') : `<div class="empty-note">Kutilayotgan e'lon yo'q</div>`;

  const sEl = document.getElementById('pending-subs-list');
  sEl.innerHTML = (data.subscriptions || []).length ? data.subscriptions.map(s => `
    <div class="sr-card">
      <div class="sr-top">
        <div class="sr-name">${s.full_name || 'Nomsiz'}${s.username ? ' · @' + s.username : ''}</div>
        <span class="sr-status yangi">#${s.id}</span>
      </div>
      ${s.receipt_warning ? `<div class="ai-warn-badge">\U0001F916⚠️ AI ogohlantirishi: ${s.receipt_warning}</div>` : ''}
      <div class="sr-meta">\U0001F194 user_id: ${s.user_id} · \U0001F553 ${s.created_at}</div>
      ${s.receipt_photo ? `<div class="photo-thumbs"><img src="/photo/${s.receipt_photo}" loading="lazy"></div>` : ''}
      <div class="sr-actions">
        <button class="approve" onclick="approvePendingSub(${s.id})">✅ Tasdiqlash</button>
        <button onclick="rejectPendingSub(${s.id})">❌ Rad etish</button>
      </div>
    </div>
  `).join('') : `<div class="empty-note">Kutilayotgan obuna so'rovi yo'q</div>`;
}
async function approvePendingListing(id) {
  const res = await fetch(`/api/admin/pending/listing/${id}/approve`, { method: 'POST' });
  if (!res.ok) alert("Xatolik: kanalga joylashda muammo bo'ldi.");
  loadPending();
}
async function rejectPendingListing(id) {
  const reason = prompt('Rad etish sababini yozing:');
  if (!reason) return;
  await fetch(`/api/admin/pending/listing/${id}/reject?reason=${encodeURIComponent(reason)}`, { method: 'POST' });
  loadPending();
}
async function approvePendingSub(id) {
  await fetch(`/api/admin/pending/subscription/${id}/approve`, { method: 'POST' });
  loadPending();
}
async function rejectPendingSub(id) {
  const reason = prompt('Rad etish sababini yozing:');
  if (!reason) return;
  await fetch(`/api/admin/pending/subscription/${id}/reject?reason=${encodeURIComponent(reason)}`, { method: 'POST' });
  loadPending();
}

async function loadInquiries() {
  const res = await fetch('/api/listing-inquiries');
  const items = await res.json();
  const badge = document.getElementById('inquiries-badge');
  const pending = items.filter(i => i.status === 'yangi').length;
  badge.textContent = pending > 0 ? pending : '';
  const listEl = document.getElementById('inquiries-list');
  if (!items.length) { listEl.innerHTML = `<div class="empty-note">Hali so'rov yo'q</div>`; return; }
  listEl.innerHTML = items.map(r => `
    <div class="sr-card">
      <div class="sr-top">
        <div class="sr-name">${r.name || 'Nomsiz'}</div>
        <span class="sr-status ${r.status === 'yangi' ? 'yangi' : 'yopiq'}">${r.status}</span>
      </div>
      <div class="sr-meta">
        \U0001F3E0 ${r.listing_manzil || ('E\\'lon #' + r.listing_id)}<br>
        \U0001F4DE ${r.phone || '-'} \u00b7 \U0001F553 ${r.created_at}
        ${r.message ? '<br>\U0001F4AC ' + r.message : ''}
      </div>
      <div class="sr-actions">
        <a href="/uy/${r.listing_id}" target="_blank" style="flex:1;"><button style="width:100%;">\U0001F3E0 E'lonni ko'rish</button></a>
        <button class="approve" onclick="updateInquiry(${r.id})">\u2705 Ko'rib chiqildi</button>
        <button class="reject" onclick="deleteInquiry(${r.id})">\U0001F5D1 O'chirish</button>
      </div>
    </div>
  `).join('');
}
async function updateInquiry(id) {
  await fetch(`/api/listing-inquiries/${id}?status=yopiq`, { method: 'POST' });
  loadInquiries();
}
async function deleteInquiry(id) {
  if (!confirm("So'rovni butunlay o'chirasizmi?")) return;
  await fetch(`/api/listing-inquiries/${id}/delete`, { method: 'POST' });
  loadInquiries();
}

async function loadModerators() {
  const res = await fetch('/api/moderator-stats');
  const items = await res.json();
  const tbody = document.querySelector('#moderators-table tbody');
  if (!items.length) { tbody.innerHTML = `<tr><td colspan="7" class="empty-note">Hali moderator qo'shilmagan</td></tr>`; return; }
  tbody.innerHTML = items.map(m => `
    <tr>
      <td><b>${m.full_name}</b>${m.username ? ' &middot; @' + m.username : ''}${m.is_super ? ' <span style="background:#FDF3DE;color:#D6960B;font-size:10.5px;font-weight:800;padding:2px 7px;border-radius:7px;">\U0001F31F SUPER</span>' : ''}<br><span style="color:var(--muted);font-size:11px;">ID: ${m.user_id}</span></td>
      <td>${(m.added_at || '-').slice(0, 10)}</td>
      <td>${m.total}</td>
      <td style="color:#16A34A;font-weight:700;">${m.approved}</td>
      <td style="color:#C0362C;font-weight:700;">${m.rejected}</td>
      <td>${m.last_activity ? m.last_activity.slice(0, 16) : '—'}</td>
      <td style="white-space:nowrap;">
        <button class="btn btn-secondary" style="padding:5px 10px;font-size:11.5px;" onclick="toggleModeratorSuperAction(${m.user_id}, ${!m.is_super})">${m.is_super ? "⬇️ Oddiy qilish" : "\U0001F31F Super qilish"}</button>
        <button class="btn btn-danger" style="padding:5px 10px;font-size:11.5px;" onclick="removeModeratorAction(${m.user_id})">O'chirish</button>
      </td>
    </tr>
  `).join('');
  loadExtraAdmins();
}
async function toggleModeratorSuperAction(userId, makeSuper) {
  await fetch(`/api/admin/moderators/${userId}/set-super?is_super=${makeSuper}`, { method: 'POST' });
  loadModerators();
}

let districtAliasesLoaded = false;
async function loadDistrictAliases() {
  const res = await fetch('/api/admin/district-aliases');
  const data = await res.json();
  if (!districtAliasesLoaded) {
    const sel = document.getElementById('distalias-district-select');
    sel.innerHTML = data.districts.map(d => `<option value="${d}">${d}</option>`).join('');
    districtAliasesLoaded = true;
  }
  const tbody = document.querySelector('#district-aliases-table tbody');
  if (!data.aliases.length) { tbody.innerHTML = `<tr><td colspan="4" class="empty-note">Hozircha kalit so'z yo'q</td></tr>`; return; }
  tbody.innerHTML = data.aliases.map(a => `
    <tr>
      <td><b>${a.district}</b></td>
      <td>${a.alias}</td>
      <td>${(a.added_at || '-').slice(0, 10)}${a.added_by ? '' : ' (dastlabki)'}</td>
      <td><button class="btn btn-danger" style="padding:5px 10px;font-size:11.5px;" onclick="removeDistrictAliasAction(${a.id})">O'chirish</button></td>
    </tr>
  `).join('');
}
async function addDistrictAliasAction() {
  const district = document.getElementById('distalias-district-select').value;
  const input = document.getElementById('distalias-add-input');
  const alias = input.value.trim();
  if (!alias) { alert("Kalit so'z kiriting."); return; }
  await fetch(`/api/admin/district-aliases/add?district=${encodeURIComponent(district)}&alias=${encodeURIComponent(alias)}`, { method: 'POST' });
  input.value = '';
  loadDistrictAliases();
}
async function removeDistrictAliasAction(aliasId) {
  if (!confirm("Bu kalit so'zni o'chirasizmi?")) return;
  await fetch(`/api/admin/district-aliases/${aliasId}/remove`, { method: 'POST' });
  loadDistrictAliases();
}

async function loadAiUsage() {
  const res = await fetch('/api/admin/ai-usage');
  const s = await res.json();
  const el = document.getElementById('ai-usage-stats');
  if (!s.calls) { el.innerHTML = `<div class="empty-note">Hozircha AI chaqiruvi bo'lmagan</div>`; return; }
  el.innerHTML = `
    <div style="display:flex;gap:24px;flex-wrap:wrap;">
      <div><div style="font-size:22px;font-weight:800;">${s.calls}</div><div class="panel-sub">Chaqiruvlar</div></div>
      <div><div style="font-size:22px;font-weight:800;">$${s.cost_usd.toFixed(3)}</div><div class="panel-sub">Taxminiy xarajat</div></div>
      <div><div style="font-size:22px;font-weight:800;">${(s.input_tokens + s.output_tokens).toLocaleString()}</div><div class="panel-sub">Jami token</div></div>
      <div><div style="font-size:22px;font-weight:800;${s.errors ? 'color:var(--danger,#e5484d);' : ''}">${s.errors}</div><div class="panel-sub">Xatolik</div></div>
    </div>`;
}
async function addModeratorAction() {
  const input = document.getElementById('mod-add-input');
  const uid = parseInt(input.value.trim(), 10);
  if (!uid) { alert("To'g'ri user_id kiriting."); return; }
  await fetch(`/api/admin/moderators/add?target_user_id=${uid}`, { method: 'POST' });
  input.value = '';
  loadModerators();
}
async function removeModeratorAction(userId) {
  if (!confirm("Bu moderatorni o'chirasizmi?")) return;
  await fetch(`/api/admin/moderators/${userId}/remove`, { method: 'POST' });
  loadModerators();
}
async function loadExtraAdmins() {
  const res = await fetch('/api/admin/extra-admins');
  const rows = await res.json();
  const el = document.getElementById('extra-admins-list');
  el.innerHTML = rows.length ? rows.map(a => `
    <div class="search-result" style="cursor:default;">
      <div><b>${a.full_name}</b>${a.username ? ' · @' + a.username : ''}<br><span style="font-size:11.5px;color:var(--muted);">ID: ${a.user_id} · ${(a.added_at || '').slice(0, 10)}</span></div>
      <button class="btn btn-danger" style="padding:5px 10px;font-size:11.5px;" onclick="removeExtraAdminAction(${a.user_id})">O'chirish</button>
    </div>
  `).join('') : `<div class="empty-note">Qo'shimcha admin yo'q</div>`;
}
async function addExtraAdminAction() {
  const input = document.getElementById('admin-add-input');
  const uid = parseInt(input.value.trim(), 10);
  if (!uid) { alert("To'g'ri user_id kiriting."); return; }
  await fetch(`/api/admin/extra-admins/add?target_user_id=${uid}`, { method: 'POST' });
  input.value = '';
  loadExtraAdmins();
}
async function removeExtraAdminAction(userId) {
  if (!confirm("Bu adminni o'chirasizmi?")) return;
  const res = await fetch(`/api/admin/extra-admins/${userId}/remove`, { method: 'POST' });
  if (!res.ok) { alert("Bu admin .env orqali belgilangan — o'chirib bo'lmaydi."); return; }
  loadExtraAdmins();
}

function signupSourceLabel(src) {
  return {bot: '\U0001F916 Bot (Telegram)', site: '\u2708\uFE0F Sayt (Telegram)', google: '\U0001F7E2 Google'}[src] || src;
}
function riskClass(score) {
  if (score >= 40) return 'hi';
  if (score > 0) return 'mid';
  return 'lo';
}

async function loadSubscribers() {
  const res = await fetch('/api/admin/subscribers');
  const rows = await res.json();
  const tbody = document.querySelector('#subscribers-table tbody');
  tbody.innerHTML = rows.length ? rows.map(s => `
    <tr>
      <td><b>${s.full_name || 'Nomsiz'}</b>${s.username ? ' · @' + s.username : ''}</td>
      <td>${s.user_id}</td>
      <td>${s.phone || '-'}</td>
      <td>${(s.expire_at || '').slice(0, 10)}</td>
      <td><button class="btn btn-danger" style="padding:5px 10px;font-size:11.5px;" onclick="cancelSubscriber(${s.sub_id})">Bekor qilish</button></td>
    </tr>
  `).join('') : `<tr><td colspan="5" class="empty-note">Hozircha faol obunachi yo'q</td></tr>`;
}
async function cancelSubscriber(subId) {
  if (!confirm('Obunani bekor qilasizmi?')) return;
  await fetch(`/api/admin/subscribers/${subId}/cancel`, { method: 'POST' });
  loadSubscribers();
}

let selectedLeadIds = new Set();

async function loadLeads() {
  const res = await fetch('/api/admin/paywall-leads');
  const rows = await res.json();
  document.getElementById('leads-badge').textContent = rows.length ? rows.length : '';
  // Ro'yxatdan chiqib ketgan (masalan endi Limit sotib olgan) foydalanuvchilarni
  // tanlovdan ham avtomatik olib tashlaymiz.
  const liveIds = new Set(rows.map(r => r.user_id));
  Array.from(selectedLeadIds).forEach(id => { if (!liveIds.has(id)) selectedLeadIds.delete(id); });
  const tbody = document.querySelector('#leads-table tbody');
  tbody.innerHTML = rows.length ? rows.map(l => `
    <tr>
      <td><input type="checkbox" class="leads-row-check" value="${l.user_id}" ${selectedLeadIds.has(l.user_id) ? 'checked' : ''} onchange="toggleLeadRow(${l.user_id}, this.checked)"></td>
      <td><b>${l.full_name || 'Nomsiz'}</b>${l.username ? ' · @' + l.username : ''}</td>
      <td>${l.user_id}</td>
      <td>${l.hit_count}</td>
      <td>${(l.last_hit_at || '').slice(0, 10)}</td>
      <td>${leadStatusBadge(l)}</td>
      <td style="white-space:nowrap;">
        <button class="btn btn-secondary" style="padding:5px 10px;font-size:11.5px;" onclick="openLeadChat(${l.user_id})">\U0001F4AC Suhbat</button>
        ${l.username ? `<a class="btn btn-secondary" style="padding:5px 10px;font-size:11.5px;" href="https://t.me/${l.username}" target="_blank">Yozish</a>` : ''}
      </td>
    </tr>
  `).join('') : `<tr><td colspan="7" class="empty-note">Hozircha bunday foydalanuvchi yo'q</td></tr>`;
  updateLeadsSelectionUI();
}

function leadStatusBadge(l) {
  if (l.has_unread_reply) {
    return `<span style="background:#E8F8EE;color:#1B8A4A;font-size:11px;font-weight:700;padding:3px 9px;border-radius:999px;white-space:nowrap;">\U0001F4AC Javob kutilmoqda</span>`;
  }
  if (l.reattempted_after_contact) {
    return `<span style="background:#FFF4E5;color:#B45A00;font-size:11px;font-weight:700;padding:3px 9px;border-radius:999px;white-space:nowrap;">\U0001F501 Yana urindi</span>`;
  }
  if (l.last_message_out_at) {
    return `<span style="background:var(--bg-soft);color:var(--muted);font-size:11px;font-weight:700;padding:3px 9px;border-radius:999px;white-space:nowrap;">✉️ ${l.last_message_out_at.slice(0, 10)}</span>`;
  }
  return `<span style="color:var(--muted);font-size:12px;">—</span>`;
}

function toggleLeadRow(userId, checked) {
  if (checked) selectedLeadIds.add(userId); else selectedLeadIds.delete(userId);
  document.getElementById('leads-select-all').checked = false;
  updateLeadsSelectionUI();
}

function toggleAllLeads(checkbox) {
  document.querySelectorAll('.leads-row-check').forEach(cb => {
    cb.checked = checkbox.checked;
    const uid = parseInt(cb.value, 10);
    if (checkbox.checked) selectedLeadIds.add(uid); else selectedLeadIds.delete(uid);
  });
  updateLeadsSelectionUI();
}

function updateLeadsSelectionUI() {
  document.getElementById('leads-selected-count').textContent = selectedLeadIds.size;
  document.getElementById('leads-send-btn').disabled = selectedLeadIds.size === 0;
}

async function sendLeadsMessage() {
  const message = document.getElementById('leads-message').value.trim();
  const statusEl = document.getElementById('leads-send-status');
  if (!message) { alert('Xabar matnini kiriting.'); return; }
  if (!selectedLeadIds.size) return;
  if (!confirm(`${selectedLeadIds.size} ta foydalanuvchiga shu xabar yuborilsinmi?`)) return;
  const btn = document.getElementById('leads-send-btn');
  btn.disabled = true;
  statusEl.textContent = 'Yuborilmoqda...';
  try {
    const res = await fetch('/api/admin/paywall-leads/message', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_ids: Array.from(selectedLeadIds), message }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      const failedCount = (data.failed || []).length;
      statusEl.textContent = `✅ ${data.sent} ta yetib bordi` + (failedCount ? `, ${failedCount} ta yetmadi (ehtimol botni bloklagan)` : '');
    } else {
      statusEl.textContent = '❌ Xatolik: ' + (data.detail || "noma'lum xatolik");
    }
  } catch (e) {
    statusEl.textContent = '❌ Internet aloqasida xatolik.';
  }
  updateLeadsSelectionUI();
}

function escapeHtml(s) {
  const d = document.createElement('div');
  d.textContent = s == null ? '' : String(s);
  return d.innerHTML;
}

let leadChatUserId = null;

async function openLeadChat(userId) {
  leadChatUserId = userId;
  document.getElementById('lead-chat-modal').innerHTML = `
    <div class="modal-overlay" onclick="if(event.target===this) closeLeadChat()">
      <div class="modal-box" style="max-width:480px;display:flex;flex-direction:column;max-height:86vh;">
        <button class="modal-close" onclick="closeLeadChat()">✕</button>
        <h3>\U0001F4AC Suhbat (user_id: ${userId})</h3>
        <div id="lead-chat-thread" style="flex:1;overflow-y:auto;margin:4px 0 14px;padding-right:2px;min-height:120px;">
          <div class="empty-note">Yuklanmoqda...</div>
        </div>
        <div style="display:flex;gap:8px;">
          <textarea id="lead-chat-reply" rows="2" style="flex:1;resize:vertical;font:inherit;padding:8px;border-radius:10px;border:1px solid var(--line);" placeholder="Javob yozing..."></textarea>
          <button class="btn btn-primary" onclick="sendLeadChatReply()">Yuborish</button>
        </div>
      </div>
    </div>`;
  await loadLeadChatThread();
}

async function loadLeadChatThread() {
  if (!leadChatUserId) return;
  const res = await fetch(`/api/admin/paywall-leads/${leadChatUserId}/conversation`);
  const msgs = await res.json();
  const el = document.getElementById('lead-chat-thread');
  if (!el) return; // modal shu orada yopilgan bo'lishi mumkin
  el.innerHTML = msgs.length ? msgs.map(m => `
    <div style="display:flex;${m.direction === 'out' ? 'justify-content:flex-end;' : ''}margin-bottom:8px;">
      <div style="max-width:78%;padding:8px 12px;border-radius:14px;font-size:13.5px;line-height:1.45;white-space:pre-wrap;
        ${m.direction === 'out' ? 'background:var(--brand);color:#fff;border-bottom-right-radius:4px;' : 'background:var(--bg-soft);color:var(--ink);border-bottom-left-radius:4px;'}">
        ${escapeHtml(m.message)}
        <div style="font-size:10px;opacity:.7;margin-top:3px;">${(m.created_at || '').slice(0, 16)}</div>
      </div>
    </div>
  `).join('') : `<div class="empty-note">Hali yozishma yo'q</div>`;
  el.scrollTop = el.scrollHeight;
}

function closeLeadChat() {
  leadChatUserId = null;
  document.getElementById('lead-chat-modal').innerHTML = '';
}

async function sendLeadChatReply() {
  const textarea = document.getElementById('lead-chat-reply');
  const message = textarea.value.trim();
  if (!message || !leadChatUserId) return;
  textarea.disabled = true;
  try {
    const res = await fetch('/api/admin/paywall-leads/message', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_ids: [leadChatUserId], message }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.sent) {
      textarea.value = '';
      await loadLeadChatThread();
      loadLeads();
    } else {
      alert("Yuborilmadi (foydalanuvchi botni bloklagan bo'lishi mumkin).");
    }
  } catch (e) {
    alert('Internet aloqasida xatolik.');
  }
  textarea.disabled = false;
}

async function loadFlagged() {
  const res = await fetch('/api/admin/flagged-users');
  const rows = await res.json();
  document.getElementById('flagged-badge').textContent = rows.length ? rows.length : '';
  const el = document.getElementById('flagged-list');
  el.innerHTML = rows.length ? rows.map(f => `
    <div class="search-result" onclick="showUserCard(${f.user_id})">
      <div><b>${f.full_name || 'Nomsiz'}</b>${f.username ? ' · @' + f.username : ''}<br><span style="font-size:11.5px;color:var(--muted);">ID: ${f.user_id} · ${f.lifetime} ta ko'rish</span></div>
      <div class="risk-score ${riskClass(f.score)}">${f.score} ball</div>
    </div>
  `).join('') : `<div class="empty-note">Hozircha xavfli foydalanuvchi yo'q</div>`;
}

async function showUserCard(userId) {
  const res = await fetch(`/api/admin/user-card/${userId}`);
  if (!res.ok) { alert('Foydalanuvchi topilmadi.'); return; }
  const u = await res.json();
  const r = u.risk;
  const reasons = (r.reasons || []).map(x => `<li>${x}</li>`).join('');
  document.getElementById('user-card-modal').innerHTML = `
    <div class="modal-overlay" onclick="if(event.target===this) closeUserCard()">
      <div class="modal-box">
        <button class="modal-close" onclick="closeUserCard()">✕</button>
        <h3>\U0001F464 ${u.full_name || 'Nomsiz'}${u.username ? ' · @' + u.username : ''}</h3>
        <div class="uc-row"><span class="uc-k">user_id</span><span class="uc-v">${u.user_id}</span></div>
        <div class="uc-row"><span class="uc-k">Telefon</span><span class="uc-v">${u.phone || '—'}</span></div>
        <div class="uc-row"><span class="uc-k">Ro'yxatdan o'tgan</span><span class="uc-v">${(u.created_at || '').slice(0, 10) || '—'}</span></div>
        <div class="uc-row"><span class="uc-k">Kirish usuli</span><span class="uc-v">${signupSourceLabel(u.signup_source)}</span></div>
        <div class="uc-row"><span class="uc-k">Obuna</span><span class="uc-v">${u.subscribed ? '✅ ' + (u.subscription_expire || '').slice(0, 10) + ' gacha' : "❌ yo'q"}</span></div>
        <div class="uc-row"><span class="uc-k">Xavf balli</span><span class="uc-v risk-score ${riskClass(r.score)}">${r.score}</span></div>
        <div class="uc-row"><span class="uc-k">Bergan e'lonlari</span><span class="uc-v">${u.listings_count}</span></div>
        <div class="uc-row"><span class="uc-k">Shikoyat qilgan</span><span class="uc-v">${u.reports_made}</span></div>
        <div class="uc-row"><span class="uc-k">Unga shikoyat qilingan</span><span class="uc-v">${u.reports_received}</span></div>
        ${u.banned ? '<div class="uc-row"><span class="uc-k">Holat</span><span class="uc-v" style="color:#C0362C;">⛔ Cheklangan</span></div>' : ''}
        ${reasons ? `<ul class="uc-reasons">${reasons}</ul>` : ''}
        <div class="uc-actions">
          ${u.subscribed ? `<button class="btn btn-secondary" onclick="cancelUserSub(${u.user_id})">Obunani bekor qilish</button>` : ''}
          ${u.banned
            ? `<button class="btn btn-secondary" onclick="unbanUserAction(${u.user_id})">Cheklovni olib tashlash</button>`
            : `<button class="btn btn-danger" onclick="banUserAction(${u.user_id})">Botdan cheklash</button>`}
        </div>
      </div>
    </div>`;
}
function closeUserCard() { document.getElementById('user-card-modal').innerHTML = ''; }
async function banUserAction(userId) {
  const reason = prompt('Cheklash sababi:', 'Admin tomonidan cheklandi (shubhali faollik)');
  if (reason === null) return;
  await fetch(`/api/admin/user/${userId}/ban?reason=${encodeURIComponent(reason)}`, { method: 'POST' });
  showUserCard(userId); loadFlagged();
}
async function unbanUserAction(userId) {
  await fetch(`/api/admin/user/${userId}/unban`, { method: 'POST' });
  showUserCard(userId); loadFlagged();
}
async function cancelUserSub(userId) {
  if (!confirm('Obunani bekor qilasizmi?')) return;
  await fetch(`/api/admin/user/${userId}/cancel-subscription`, { method: 'POST' });
  showUserCard(userId); loadSubscribers();
}

async function runUserSearch() {
  const q = document.getElementById('usersearch-q').value.trim();
  const el = document.getElementById('usersearch-results');
  if (!q) { el.innerHTML = ''; return; }
  const res = await fetch(`/api/admin/user-search?q=${encodeURIComponent(q)}`);
  const rows = await res.json();
  el.innerHTML = rows.length ? rows.map(u => `
    <div class="search-result" onclick="showUserCard(${u.user_id})">
      <div><b>${u.full_name || 'Nomsiz'}</b>${u.username ? ' · @' + u.username : ''}<br><span style="font-size:11.5px;color:var(--muted);">ID: ${u.user_id}${u.phone ? ' · ' + u.phone : ''}</span></div>
      <div>→</div>
    </div>
  `).join('') : `<div class="empty-note">Hech narsa topilmadi</div>`;
}
document.getElementById('usersearch-q') && document.getElementById('usersearch-q').addEventListener('keydown', e => { if (e.key === 'Enter') runUserSearch(); });

async function loadBlocked() {
  const res = await fetch('/api/admin/blocked-phones');
  const rows = await res.json();
  const tbody = document.querySelector('#blocked-table tbody');
  if (!rows.length) { tbody.innerHTML = `<tr><td colspan="4" class="empty-note">Bloklangan raqam yo'q</td></tr>`; return; }
  tbody.innerHTML = rows.map(r => {
    const digits = (r.phone || '').replace(/\\D/g, '');
    return `
    <tr>
      <td><b>${r.phone}</b></td>
      <td>${r.reason || '—'}</td>
      <td>${(r.blocked_at || '').slice(0, 16)}</td>
      <td style="white-space:nowrap;">
        <button class="btn btn-secondary" style="padding:5px 10px;font-size:11.5px;" onclick="editBlockedPhoneAction('${digits}', '${(r.reason || '').replace(/'/g, "\\'")}')">✏️ Tahrirlash</button>
        <button class="btn btn-danger" style="padding:5px 10px;font-size:11.5px;" onclick="unblockPhoneAction('${digits}')">✅ Blokdan chiqarish</button>
      </td>
    </tr>`;
  }).join('');
}
async function addBlockedPhone() {
  const phone = document.getElementById('block-phone-input').value.trim();
  const reason = document.getElementById('block-reason-input').value.trim();
  if (!phone || !reason) { alert('Raqam va sababni kiriting.'); return; }
  const res = await fetch(`/api/admin/blocked-phones/add?phone=${encodeURIComponent(phone)}&reason=${encodeURIComponent(reason)}`, { method: 'POST' });
  if (!res.ok) { alert("Raqam formati noto'g'ri."); return; }
  document.getElementById('block-phone-input').value = '';
  document.getElementById('block-reason-input').value = '';
  loadBlocked();
}
async function unblockPhoneAction(digits) {
  await fetch(`/api/admin/blocked-phones/${digits}/unblock`, { method: 'POST' });
  loadBlocked();
}
async function editBlockedPhoneAction(digits, currentReason) {
  const reason = prompt('Yangi sababni yozing:', currentReason);
  if (reason === null || !reason.trim()) return;
  const res = await fetch(`/api/admin/blocked-phones/${digits}/edit?reason=${encodeURIComponent(reason.trim())}`, { method: 'POST' });
  if (!res.ok) { alert("Saqlab bo'lmadi."); return; }
  loadBlocked();
}

async function loadSettings() {
  const res = await fetch('/api/admin/settings');
  const rows = await res.json();
  const el = document.getElementById('settings-list');

  // Guruhlarga ajratish - API qaytargan tartibni saqlab (bot/constants.py:
  // SETTINGS_FIELDS'dagi GROUP_ORDER bilan bir xil ketma-ketlik).
  const groups = [];
  const byGroup = {};
  rows.forEach(s => {
    const g = s.group || 'Boshqa';
    if (!byGroup[g]) { byGroup[g] = []; groups.push(g); }
    byGroup[g].push(s);
  });

  el.innerHTML = groups.map((g, i) => `
    <details class="settings-group" ${i === 0 ? 'open' : ''}>
      <summary>
        <span>${g}</span>
        <span class="sg-count">${byGroup[g].length} ta sozlama</span>
        <span class="sg-arrow">▶</span>
      </summary>
      <div class="settings-group-body">
        ${byGroup[g].map(s => `
          <div class="settings-card">
            <div>
              <div class="sc-label">${s.label}</div>
              ${s.hint ? `<div class="sc-hint">${s.hint}</div>` : ''}
            </div>
            <div class="sc-value">
              ${s.kind === 'bool'
                ? `<button class="toggle-btn ${s.value === '1' ? 'on' : ''}" onclick="toggleBoolSetting('${s.key}', this)"></button>`
                : `<b>${s.value}</b><button class="btn btn-secondary" style="padding:6px 12px;font-size:12px;" onclick="editSetting('${s.key}', '${s.value}')">Tahrirlash</button>`}
            </div>
          </div>
        `).join('')}
      </div>
    </details>
  `).join('');
}
async function toggleBoolSetting(key, btn) {
  const next = btn.classList.contains('on') ? '0' : '1';
  await fetch(`/api/admin/settings?key=${encodeURIComponent(key)}&value=${next}`, { method: 'POST' });
  loadSettings();
}
async function editSetting(key, current) {
  const value = prompt('Yangi qiymat:', current);
  if (value === null) return;
  const res = await fetch(`/api/admin/settings?key=${encodeURIComponent(key)}&value=${encodeURIComponent(value)}`, { method: 'POST' });
  if (!res.ok) { alert("Qiymat noto'g'ri formatda."); return; }
  loadSettings();
}
async function sendBroadcast() {
  const title = document.getElementById('broadcast-title').value.trim();
  const body = document.getElementById('broadcast-body').value.trim();
  if (!title || !body) { alert('Sarlavha va matnni kiriting.'); return; }
  if (!confirm('Bu xabar BARCHA foydalanuvchilarga yuboriladi. Davom etamizmi?')) return;
  const res = await fetch(`/api/admin/broadcast?title=${encodeURIComponent(title)}&body=${encodeURIComponent(body)}`, { method: 'POST' });
  const data = await res.json();
  document.getElementById('broadcast-title').value = '';
  document.getElementById('broadcast-body').value = '';
  alert(`Xabar ${data.sent || 0} ta foydalanuvchiga yuborildi.`);
}

async function sendChannelPost() {
  const text = document.getElementById('channelpost-text').value.trim();
  const photoInput = document.getElementById('channelpost-photo');
  const resultEl = document.getElementById('channelpost-result');
  if (!text) { alert('Matnni kiriting.'); return; }
  if (!confirm('Bu post DARHOL kanalga chiqadi. Davom etamizmi?')) return;
  const form = new FormData();
  form.append('text', text);
  if (photoInput.files[0]) form.append('photo', photoInput.files[0]);
  resultEl.textContent = 'Yuborilmoqda...';
  resultEl.style.color = 'var(--muted)';
  try {
    const res = await fetch('/api/admin/channel-post', { method: 'POST', body: form });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      resultEl.textContent = '✅ Kanalga yuborildi.';
      resultEl.style.color = '#16A34A';
      document.getElementById('channelpost-text').value = '';
      photoInput.value = '';
    } else {
      resultEl.textContent = '❌ Xatolik: ' + (data.detail || "noma'lum xatolik");
      resultEl.style.color = '#DC2626';
    }
  } catch (err) {
    resultEl.textContent = '❌ Tarmoq xatoligi.';
    resultEl.style.color = '#DC2626';
  }
}

async function loadSupport() {
  const res = await fetch('/api/admin/support-requests');
  const rows = await res.json();
  document.getElementById('support-badge').textContent = rows.length ? rows.length : '';
  const el = document.getElementById('support-list');
  el.innerHTML = rows.length ? rows.map(r => `
    <div class="sr-card">
      <div class="sr-top">
        <div class="sr-name">${r.full_name || 'Nomsiz'}${r.username ? ' · @' + r.username : ''}</div>
        <span class="sr-status yangi">${r.status}</span>
      </div>
      <div class="sr-meta">\U0001F4AC ${r.message}<br>\U0001F553 ${r.created_at}</div>
      <div class="inline-form" style="margin-top:8px;">
        <div class="form-row"><input type="text" id="support-reply-${r.id}" placeholder="Javob yozing..."></div>
        <button class="btn btn-primary" onclick="replySupportRequest(${r.id})">Yuborish</button>
        <button class="btn btn-danger" onclick="deleteSupportRequest(${r.id})">\U0001F5D1 O'chirish</button>
      </div>
    </div>
  `).join('') : `<div class="empty-note">Hozircha so'rov yo'q</div>`;
}
async function replySupportRequest(id) {
  const input = document.getElementById(`support-reply-${id}`);
  const reply = input.value.trim();
  if (!reply) return;
  await fetch(`/api/admin/support-requests/${id}/reply?reply=${encodeURIComponent(reply)}`, { method: 'POST' });
  loadSupport();
}
async function deleteSupportRequest(id) {
  if (!confirm("So'rovni butunlay o'chirasizmi?")) return;
  await fetch(`/api/admin/support-requests/${id}/delete`, { method: 'POST' });
  loadSupport();
}

async function loadMap() {
  const map = L.map('map', { tap: true }).setView([41.311081, 69.240562], 11);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '&copy; OpenStreetMap', maxZoom: 19 }).addTo(map);
  const res = await fetch('/api/listings');
  const listings = await res.json();
  listings.forEach(l => {
    const marker = L.circleMarker([l.latitude, l.longitude], { radius: 8, fillColor: '#FF3B5C', color: '#fff', weight: 2, fillOpacity: 0.9 }).addTo(map);
    if (l.narx) marker.bindTooltip(l.narx, { permanent: true, direction: 'top', className: 'price-label', offset: [0, -6] });
    const postBtn = l.post_link ? `<br><a href="${l.post_link}" target="_blank" class="post-link-btn">\U0001F4E2 Kanaldagi postni ko'rish</a>` : '';
    marker.bindPopup(`<b>${l.manzil || ''}</b><br>\U0001F3AF ${l.moljal || ''}<br>\U0001F6CF ${l.xona || ''} \u2014 \U0001F4B0 ${l.narx || ''}<br>\U0001F465 ${l.kimlarga || ''}<br><small>#${l.id}</small>${postBtn}`);
  });
}

loadStats();
loadPeriodStats('daily');
loadInquiries();
loadModerators();
loadPending();
loadSubscribers();
loadLeads();
loadFlagged();
loadBlocked();
loadSettings();
loadSupport();
loadDistrictAliases();
loadAiUsage();
setInterval(loadStats, 60000);
setInterval(loadInquiries, 30000);
setInterval(loadModerators, 60000);
setInterval(loadPending, 30000);
setInterval(loadSubscribers, 60000);
setInterval(loadLeads, 60000);
setInterval(loadFlagged, 60000);
setInterval(loadBlocked, 60000);
setInterval(loadSupport, 30000);
</script>
</body>
</html>
"""

# MUHIM: ADMIN_HTML statik satr (server-hisoblangan o'zgaruvchisiz) - Mini
# App qobig'ini (yopish tugmasi, brend rangi) import vaqtida BIR MARTA shu
# yerda <body> tegidan keyin qo'shamiz. Oddiy brauzerda bu HECH NARSANI
# o'zgartirmaydi (webapp_chrome_html() faqat Telegram ichida ishga tushadi).
ADMIN_HTML = ADMIN_HTML.replace("<body>\n", "<body>\n" + webapp_chrome_html() + "\n", 1)

