# Nihol Estate — Telegram bot + web sayt + CRM

Rieltor uchun yagona tizim. Bitta baza fayli, bitta server — **o'zi bilan olib yuriladi**: alohida baza yoki Redis o'rnatish shart emas.

- **Sotuv va ijara.** Har bir e'lon sotuv yoki ijara (oylik narx, depozit, muddat, kommunal, mebel, uy hayvonlari).
- **Telegram bot.** Mijozlar uchun: katalog (sotuv/ijara), bosqichli qidiruv va obuna, saqlash, ko'rishga yozilish, uy sotish arizasi.
  Xodimlar uchun: e'lon qo'shish (rasm, video, lokatsiya), mening lidlarim (issiqlari birinchi), keyingi qadam va rad sababi tugmalari,
  topshiriqlarim, shaxsiy KPI ball. Xodim taklif havolasi orqali ulanadi; guruh/kanal botni qo'shish bilan ulanadi.
- **Web sayt.** Sharqona oltin dizayn, sotuv/ijara katalogi va filtrlar, interaktiv xarita, e'lon sahifasi (galereya, video, bozor narxi
  bilan solishtirish, ipoteka kalkulyatori), lid formasi, SEO (sitemap, schema.org, Open Graph).
- **Admin panel** (`/admin`). Rollar: rahbar, admin, moderator. Bosh sahifa, CRM (lid kartochkasi: tarix, izoh, qo'ng'iroq, keyingi qadam,
  ko'rsatuvlar, topshiriqlar, mos e'lonlar), topshiriqlar (muddat, ustuvorlik), tahlil va vaznli KPI (A–D), e'lonlar, xodimlar,
  sozlamalar (bot token, kanallar, guruhlar — «Ulanishlarni tekshirish»), API va webhooklar, tizim holati (RAM, disk, zaxira).
- **REST API** (`/api/docs`). E'lonlar, lid qo'shish, bosqich, KPI; kalitlar va ruxsatlar paneldan; webhooklar HMAC imzo bilan.
- **Worker.** Rasm/video, kanalga avtopost (albom + matn, sotilganda «SOTILDI»), eslatmalar (ko'rsatuv, topshiriq, keyingi qadam),
  lid javob muddati (SLA), kunlik hisobot rahbarga, RAM/disk/servis ogohlantirishi, har kuni avtomatik zaxira.

## Texnologiyalar

| Qism | Texnologiya |
|---|---|
| Til | Python 3.13 |
| Bot | aiogram 3.31 (FSM holati bazada) |
| Sayt va admin | FastAPI 0.165 + Jinja2, build bosqichisiz CSS/JS |
| Baza | SQLite (WAL rejimi, `data/nihol.db`), SQLAlchemy 2.1 (async), Alembic. Xohlansa PostgreSQL |
| Kesh va navbat | Shu bazaning o'zida (`kv`, `jobs` jadvallari) + jarayon xotirasidagi HTML kesh |
| Media | Pillow (WebP, 3 o'lcham), ffmpeg (H.264 720p) |
| Server | Docker Compose, Caddy (avtomatik HTTPS, HTTP/3) |

## Arxitektura

```
            ┌────────────┐   HTTPS   ┌───────────────────────────────┐
 Brauzer ──►│   Caddy    │──────────►│ web (uvicorn × 3 jarayon)     │──┐
            │static/media│           │ sayt + admin + xotira HTML kesh│  │
            └────────────┘           └───────────────────────────────┘  │
 Telegram ◄──► bot (aiogram) ─────────────────────────────────────────────┼──► data/nihol.db (SQLite WAL)
               worker (media, xabarlar, kanal, eslatmalar) ───────────────┘    data/media (WebP/MP4)
```

Hamma ma'lumot bitta `data/` papkasida: baza, rasmlar, zaxiralar. Loyihani ko'chirish = papkani ko'chirish.

## Yuklama testi (2 yadro, Locust, SQLite)

| Ssenariy | Natija |
|---|---|
| **1000 ta bir vaqtdagi tashrifchi** (sahifalar orasida 1–3 soniya) | 475 so'rov/s, mediana **2 ms**, p99 **60 ms**, server xatosi **0** |

Tayyor HTML har jarayon xotirasida saqlanadi; kesh eskirganda sahifani faqat bitta so'rov quradi (single-flight);
baza ulanishi render paytida band bo'lib turmaydi; ko'rishlar soni xotirada yig'ilib, 30 soniyada bir yoziladi.

## Noutbukda ishga tushirish (Windows / Mac / Linux)

Faqat Python 3.12+ kerak.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python run.py
```

`run.py` o'zi: `.env` yaratadi, bazani tayyorlaydi, birinchi admin uchun login/parol so'raydi va sayt, bot,
worker'ni ishga tushiradi. Brauzerda **http://localhost:8000/admin** → **Sozlamalar** → bot token, kanal, guruhlar.
Video siqish uchun ffmpeg kerak (ixtiyoriy — bo'lmasa rasmlar baribir ishlaydi).

## Serverga o'rnatish (Ubuntu 24.04, 2 vCPU / 4 GB)

```bash
curl -fsSL https://get.docker.com | sh
git clone <repo> /opt/nihol_estatebot && cd /opt/nihol_estatebot
cp .env.example .env && nano .env      # DOMAIN, BASE_URL, SECRET_KEY
docker compose up -d --build
docker compose exec web python -m nihol.cli create-admin admin "Ism Familiya"
```

Domen DNS'i (A yozuv) server IP'siga yo'naltirilgan bo'lishi kerak — Caddy SSL sertifikatni o'zi oladi.
Keyin `https://DOMAIN/admin` → **Sozlamalar**: bot token (saqlanishi bilan bot o'zi qayta ishga tushadi),
kanal, admin/moderatsiya guruhlari; **Xodimlar** bo'limida xodimlarni Telegram ID'si bilan qo'shing.

### Zaxira nusxa
```bash
chmod +x scripts/backup.sh
echo '15 3 * * * root /opt/nihol_estatebot/scripts/backup.sh >> /var/log/nihol-backup.log 2>&1' > /etc/cron.d/nihol-backup
```
Zaxiralar `data/backups/` da (14 kun). Noutbukda: `python -m nihol.cli backup` (PYTHONPATH=src).

### Yangilash
```bash
git pull && docker compose up -d --build
```

## Disk to'lmasligi uchun

- Asl rasm saqlanmaydi, faqat WebP nusxalari qoladi. 2400×1800 o'lchamli JPEG (~150 KB) 3 o'lchamda jami ~31 KB ga tushadi. Telefon rasmlarida tejash yanada katta bo'ladi.
- Video 720p H.264 formatiga o'tkaziladi. Hajm va davomiylik limitlari sozlamalarda belgilanadi.
- Sotilgan e'lonlarning medialari X kundan keyin o'chiriladi va faqat muqova rasmi qoladi.
- Disk to'lishi belgilangan foizdan oshsa, admin guruhga ogohlantirish keladi.
- Docker loglari aylanma tarzda yoziladi (har bir servis uchun 3 × 20 MB).
- Muddati o'tgan kesh kalitlari worker tomonidan har daqiqada tozalanadi; HTML kesh har jarayonda 2000 sahifa bilan cheklangan.

## Ishlab chiqish

```bash
PYTHONPATH=src python -m nihol.cli demo         # 24 ta namunaviy e'lon
PYTHONPATH=src python tests/test_bot_flow.py    # bot+worker oqimi testi (Telegramsiz, alohida servis kerak emas)
ruff check src tests run.py
```

## Keyingi bosqichlar

- Saytning rus tilidagi versiyasi
- Admin panelda e'lonni tahrirlash (hozir e'lonlar bot orqali qo'shiladi)
- Botda agent kalendari: kunlik ko'rsatuvlar ro'yxati
- Media'ni tashqi S3'ga ko'chirish (kod S3-mos tuzilmaga tayyor)
