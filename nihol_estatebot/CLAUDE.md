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
  models/__init__.py   # barcha jadvallar
  services/
    settings.py        # ADMIN PANEL SOZLAMALARI: DEFS ro'yxati, cfg(), save(), maxfiylar Fernet bilan shifrlanadi
    catalog.py         # qidiruv/filtr, caption(), headline(), specs() — sayt, bot, kanal uchun umumiy
    leads.py           # lid yaratish, agentga taqsimlash, bosqichlar, kpi()
    media.py           # rasm -> 3 o'lchamda WebP + watermark; video -> 720p; disk nazorati
    auth.py            # scrypt parol
  web/app.py, site.py, admin.py, templates/{site,admin}, static/
  bot/main.py, common.py, storage.py (FSM bazada), handlers/{agent,client}.py
  worker/main.py       # media, notify, kanal jadvali, ko'rishlar, eslatmalar/SLA/obuna/lifecycle
  cli.py               # genkey, create-admin, ensure-admin, demo, backup
run.py                 # hammasini bitta buyruqda ishga tushiradi (migratsiya + web + bot + worker, kuzatuv)
migrations/            # Alembic
tests/test_bot_flow.py # bot+worker oqimi, soxta Telegram sessiya bilan
deploy/Caddyfile, docker-compose.yml, Dockerfile, scripts/backup.sh
```

## Qoidalar (majburiy)
1. **Yangi sozlama** kerak bo'lsa — `services/settings.py` dagi `DEFS` ga qo'shing (admin forma avtomatik chiqadi), kodda `await cfg("kalit")`. `.env` ga faqat infratuzilma qiymatlari.
2. **E'lon (Property) o'zgarsa** — albatta `await bump_catalog()` (sayt HTML keshi shu bilan yangilanadi).
3. **Telegramga xabar** web yoki bot ichidan to'g'ridan-to'g'ri yuborilmaydi — `await notify(text, chat_id, ...)` (worker navbat orqali, limitlarga rioya qiladi).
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
Yuklama testi (SQLite, 2 yadro, 1000 foydalanuvchi): 474 so'rov/s, mediana 1 ms, p99 49 ms, xato 0.

## Holat (v0.1 — tayyor va sinovdan o'tgan)
Sayt (bosh sahifa, katalog+filtr, e'lon sahifasi, sotish arizasi, sitemap, schema.org), admin (dashboard KPI, CRM, e'lonlar holati,
agentlar+reja, sozlamalar), bot (katalog, qidiruv+obuna, saqlash, ko'rishga yozilish, sotish arizasi; agent: e'lon qo'shish,
mening e'lonlarim, KPI, lid tugmalari, moderatsiya), worker (media, notify, kanal jadvali+qayta post, ko'rishlar, eslatmalar, SLA,
obuna mosligi, media lifecycle, disk ogohlantirish), deploy (Compose, Caddy, backup).

## Keyingi ishlar (ustuvorlik tartibida)
1. Admin panelda e'lonni to'liq tahrirlash: maydonlar, rasm qo'shish/o'chirish/tartib, muqova tanlash, xaritada nuqta.
2. Lid kartochkasi sahifasi: tarix (LeadEvent), izohlar, ko'rsatuvlar; agent kalendari (bugun/ertangi ko'rsatuvlar) admin va botda.
3. Saytning rus tili (`/ru/...`, hreflang) va botda til tanlash (`User.lang`).
4. Tuman bo'yicha lid taqsimlash (`Agent.districts` maydoni tayyor, logika yo'q) — `lead_assign_mode=district`.
5. Hisobotlar: oylik KPI ni Excel'ga eksport, manba bo'yicha konversiya, e'lon bo'yicha ko'rish/lid statistikasi.
6. Kanal postini sozlash: shablon matni admin paneldan, sotilganda kanaldagi postni "SOTILDI" ga tahrirlash (`ChannelPost.message_id` bor).
7. Sayt: sevimlilar (localStorage), "o'xshash narx" bloki, ipoteka kalkulyatori, e'lon sahifasida video.
8. Pytest + GitHub Actions (ruff, testlar), Sentry yoki oddiy xato hisoboti adminga.
9. Media'ni tashqi S3'ga ko'chirish imkoniyati (sozlama orqali), agar disk yetmasa.

## Ishlash uslubi
- Katta vazifani boshlashdan oldin qisqa reja yozing; deploy, bazani o'chirish, migratsiyani orqaga qaytarish kabi qaytarib bo'lmaydigan ishlardan oldin so'rang.
- Dizayn: **sharqona uslub, asosiy rang — tilla (oltin)**, sharqona naqshlar (girih), serif sarlavhalar, yumaloq kartochkalar. Mobil (390px) va desktop (1360px) da tekshiring.
- Foydalanuvchiga javoblar o'zbek tilida.
