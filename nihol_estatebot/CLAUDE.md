# nihol_estatebot — loyiha konteksti (Claude Code uchun)

Rieltor (uy savdosi) uchun buyurtma loyiha: **Telegram bot + web sayt + admin panel (CRM, KPI) + fon worker**.
Hammasi **bitta SQLite fayl bazasida** (`data/nihol.db`) va **bitta serverda** ishlaydi (2 vCPU / 4 GB, Ubuntu 24.04, Docker Compose).
Loyiha **o'zi bilan olib yuriladigan**: alohida baza yoki Redis servisi yo'q, noutbukda `python run.py` bilan ishga tushadi.
Foydalanuvchiga ko'rinadigan barcha matnlar **o'zbek tilida** (lotin). Kod izohlari ham o'zbekcha.

## Asosiy talablar (buyurtmachidan)
- Professional daraja: zamonaviy dizayn, ishonchlilik, xavfsizlik.
- Bir vaqtda 1000 tashrifchida tizim qotmasin (yuklama testi: 470 so'rov/s, p99 84 ms, xato 0 — buni buzmang).
- **Hamma sozlama va ulanish admin paneldan** boshqarilsin (kodga tegmasdan).
- Server xotirasi va diski to'lib qolmasin. Byudjet kichik: yangi og'ir servis qo'shmang.
- Shaxsiy ma'lumotlar O'zbekistondagi serverda saqlanadi (qonun talabi).

## Stek
Python 3.13 · aiogram 3.31 · FastAPI 0.165 + Jinja2 · SQLAlchemy 2.1 async + aiosqlite (SQLite WAL) · Alembic ·
Pillow (WebP) · ffmpeg · Caddy (HTTPS) · Docker Compose. Redis YO'Q: kesh, navbat, FSM — bazadagi `kv` va `jobs` jadvallarida.
PostgreSQL ixtiyoriy (`DATABASE_URL=postgresql+asyncpg://...`) — kod ikkala bazada ishlaydi, shuni buzmang.
Frontend: build bosqichisiz oddiy CSS + vanilla JS (Node.js ishlatilmaydi — shunday qoldiring).

## Tuzilma
```
src/nihol/
  config.py            # faqat .env (SECRET_KEY, BASE_URL; baza standart data/nihol.db)
  db.py                # async engine (SQLite PRAGMA: WAL, busy_timeout), sessiya
  cache.py             # Redis o'rnini bosadi: kv_* (muddatli kalit), once(), kv_incr() (rate limit), enqueue/dequeue (jobs),
                       #   notify(), bump_catalog(), signal() (jarayonlararo), heartbeat()
  models/__init__.py   # barcha jadvallar (UTCDateTime, Agent.role, Property.deal, Task, ApiKey, Webhook, KV, Job)
  services/
    settings.py        # ADMIN PANEL SOZLAMALARI: DEFS ro'yxati, cfg(), save(), maxfiylar Fernet bilan shifrlanadi
    catalog.py         # qidiruv/filtr (deal: sale/rent), matches(), caption(), headline(), specs(), price_text(), status_label()
    leads.py           # lid yaratish, taqsimlash, set_stage (rad sababi), set_next_action, add_event, lead_score
    kpi.py             # vaznli KPI ball (A-D), voronka, manbalar, rad sabablari, pipeline, bozor narxi (m2), talab/taklif, kunlik hisobot
    tasks.py           # topshiriqlar: yaratish, holat, bot xabari
    roles.py           # rollar (rahbar/admin/moderator/agent) va ulanadigan chatlar ro'yxati (CHAT_SLOTS)
    connections.py     # Telegram ulanishlarini tekshirish (token, kanal, guruhlar)
    integrations.py    # API kalitlari (SHA-256), webhook emit() va HMAC imzo, property_public()/lead_data()
    system.py          # RAM/CPU/disk, baza va media hajmi, heartbeat, make_backup()
    media.py           # rasm -> 3 o'lchamda WebP + watermark; video -> 720p; disk nazorati
    auth.py            # scrypt parol
  web/app.py, site.py (sayt + /xarita), admin.py (kirish, e'lonlar, xodimlar, sozlamalar, API, tizim),
      admin_crm.py (dashboard, lidlar, lid kartochkasi, ko'rsatuvlar, topshiriqlar, tahlil), api.py (REST /api/v1, /api/docs)
  bot/main.py, common.py, storage.py (FSM bazada), handlers/{setup (xodim taklifi, chat ulash), agent, client}.py
  worker/main.py       # media, notify (to=guruh), kanal (albom+matn, SOTILDI tahriri), webhook, CRM eslatmalari,
                       #   kunlik hisobot, SLA/obuna/lifecycle, RAM/disk/servis ogohlantirishi, avtomatik zaxira
  cli.py               # genkey, create-admin, ensure-admin, demo, backup
run.py                 # hammasini bitta buyruqda ishga tushiradi (migratsiya + web + bot + worker, kuzatuv)
migrations/            # Alembic
tests/test_bot_flow.py # bot+worker oqimi (15 ssenariy), soxta Telegram sessiya bilan
tests/test_admin_web.py # admin panel, rollar, CRM, API, tizim holati (ASGI orqali)
deploy/Caddyfile, docker-compose.yml, Dockerfile, scripts/backup.sh
```

## Qoidalar (majburiy)
1. **Yangi sozlama** kerak bo'lsa — `services/settings.py` dagi `DEFS` ga qo'shing (admin forma avtomatik chiqadi), kodda `await cfg("kalit")`. `.env` ga faqat infratuzilma qiymatlari.
2. **E'lon (Property) o'zgarsa** — albatta `await bump_catalog()` (sayt HTML keshi shu bilan yangilanadi).
3. **Telegramga xabar** web yoki bot ichidan to'g'ridan-to'g'ri yuborilmaydi — `await notify(text, chat_id, ...)` (worker navbat orqali, limitlarga rioya qiladi). Guruhga: `notify(text, to="moderation"|"leads"|"reports")`; tugmalar: `kb=[[(matn, data)]]`.
3a. **E'lon holati o'zgarsa** — `await integrations.property_event(p, old_status)` (webhook); sotilsa `enqueue(Q_CHANNEL, {"property_id": id, "action": "sold"})`.
3b. **Rollar**: panelga `current_admin` (rahbar/admin/moderator), sozlama/xodim/API/tizim — `current_manager` (rahbar/admin). Botda moderatsiya `agent.is_admin`.
4. **Sayt sahifalari** `_render_cached()` orqali (jarayon xotirasidagi HTML kesh + single-flight lock + ulanishni erta qaytarish). Ommaviy sahifalarda cookie/sessiya ishlatmang (kesh buziladi). Sessiya faqat `/admin`. Har so'rovda bazaga yozmang (ko'rishlar xotirada yig'iladi, `flush_views()` 30 s da yozadi).
5. **Baza o'zgarishi** — faqat Alembic migratsiya: `alembic revision --autogenerate -m "..."`, tekshirib, keyin `alembic upgrade head`. SQLite uchun `render_as_batch` yoqilgan. Vaqt ustunlari faqat `UTCDateTime()` turida. Postgres'ga xos SQL (extract epoch, JSONB operatorlari) yozmang.
6. **Xavfsizlik**: token/parolni logga yozmang (httpx/aiogram loglari WARNING da); admin POST formalarida `csrf` maydoni; lid formasida honeypot + rate limit; egasining telefoni/aniq manzil faqat adminga.
7. **Resurslar**: har servisda `mem_limit` bor; og'ir ishlar (rasm, video) faqat worker'da, `asyncio.to_thread` yoki `nice` bilan. N+1 so'rovlardan qoching, kerakli indekslarni qo'shing.
8. Vaqt: bazada UTC, ko'rsatishda `Asia/Tashkent` (Jinja filtri `|local`).
9. Har o'zgarishdan keyin: `ruff check src`, `python tests/test_bot_flow.py`, kerak bo'lsa sahifalarni curl/brauzerda tekshiring. Katta o'zgarishda yuklama testini qayta o'tkazing.
10. Git: kichik, mazmunli commitlar. `.env` hech qachon commit qilinmaydi.

## Lokal ishga tushirish
```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt ruff locust
python run.py                             # .env yaratadi, migratsiya, admin so'raydi, web+bot+worker
PYTHONPATH=src python -m nihol.cli demo   # 24 ta namunaviy e'lon
PYTHONPATH=src python tests/test_bot_flow.py
```
Alohida: `uvicorn nihol.web.app:app --app-dir src --reload`, `python -m nihol.bot.main`, `python -m nihol.worker.main` (PYTHONPATH=src).
Yuklama testi (SQLite, 2 yadro, 1000 foydalanuvchi, v0.2): 475 so'rov/s, mediana 2 ms, p99 60 ms, xato 0.

## Holat (v0.2 — tayyor va sinovdan o'tgan)
v0.1 ustiga: SQLite + Redis'siz arxitektura (run.py), sotuv + ijara, xodim rollari va taklif havolasi, guruh/kanalni bot orqali
ulash va tekshirish, CRM (lid kartochkasi, keyingi qadam, rad sababi, lid bahosi, topshiriqlar va eslatmalar), vaznli KPI va
tahlil (voronka, manbalar, bozor narxi, talab/taklif, uzoq turgan e'lonlar), kunlik hisobot, tizim holati va avtomatik zaxira,
REST API + webhooklar, kanalga albom + "SOTILDI" tahriri, sharqona oltin dizayn (sayt + admin), xarita sahifasi, ipoteka kalkulyatori.

## Keyingi ishlar (ustuvorlik tartibida)
1. Admin panelda e'lonni to'liq tahrirlash: maydonlar, rasm qo'shish/o'chirish/tartib, muqova tanlash, xaritada nuqta.
2. Agent kalendari (bugun/ertangi ko'rsatuvlar) botda; ko'rsatuvdan keyin mijozdan avtomatik fikr so'rash.
3. Saytning rus tili (`/ru/...`, hreflang) va botda til tanlash (`User.lang`).
4. Tuman bo'yicha lid taqsimlash (`Agent.districts` maydoni tayyor) — `lead_assign_mode=district`.
5. Hisobotlarni Excel'ga eksport; e'lon egasiga haftalik hisobot (ko'rishlar, lidlar) — sotuvchi bilan munosabat uchun.
6. Kanal post shablonini admin paneldan sozlash.
7. Sayt: sevimlilar (localStorage), "narx tushdi" obunasi.
8. GitHub Actions (ruff + ikkala test), xato hisoboti adminga.
9. Media'ni tashqi S3'ga ko'chirish imkoniyati (sozlama orqali), agar disk yetmasa.

## Ishlash uslubi
- Katta vazifani boshlashdan oldin qisqa reja yozing; deploy, bazani o'chirish, migratsiyani orqaga qaytarish kabi qaytarib bo'lmaydigan ishlardan oldin so'rang.
- Dizayn: **sharqona uslub, asosiy rang — tilla (oltin)**, sharqona naqshlar (girih), serif sarlavhalar, yumaloq kartochkalar. Mobil (390px) va desktop (1360px) da tekshiring.
- Foydalanuvchiga javoblar o'zbek tilida.
