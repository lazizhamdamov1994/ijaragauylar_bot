# Nihol Estate — Telegram bot + web sayt + CRM

Rieltor uchun yagona tizim. Bitta baza, bitta server:

- **Telegram bot.** Mijozlar uchun: katalog, bosqichli qidiruv, qidiruvga obuna, ko'rishga yozilish, uy sotish arizasi.
  Agentlar uchun: e'lon qo'shish, o'z e'lonlarini boshqarish, shaxsiy KPI.
- **Web sayt.** Katalog va filtrlar, e'lon sahifasi (galereya, xarita), lid formasi, SEO (sitemap, schema.org, Open Graph).
- **Admin panel** (`/admin`). KPI dashboard, CRM (lid bosqichlari), e'lonlar va moderatsiya, agentlar va oylik rejalar, **barcha sozlamalar**.
- **Worker.** Rasmlarni siqish va watermark qo'yish, videoni 720p ga o'tkazish, kanalga jadval bo'yicha avtopost
  (sotilmaganlarni qayta chiqarish), ko'rsatuv eslatmalari, lidga javob muddati (SLA) nazorati, disk nazorati.

## Texnologiyalar

| Qism | Texnologiya |
|---|---|
| Til | Python 3.13 |
| Bot | aiogram 3.31 (FSM holati Redis'da) |
| Sayt va admin | FastAPI 0.165 + Jinja2, build bosqichisiz CSS/JS |
| Baza | PostgreSQL 17, SQLAlchemy 2.1 (async), Alembic migratsiyalari |
| Kesh va navbat | Valkey 8 (Redis bilan mos) |
| Media | Pillow (WebP, 3 o'lcham), ffmpeg (H.264 720p) |
| Server | Docker Compose, Caddy (avtomatik HTTPS, HTTP/3) |

## Arxitektura

```
            ┌────────────┐   HTTPS   ┌──────────────────────────────┐
 Brauzer ──►│   Caddy    │──────────►│ web (uvicorn × 3 jarayon)    │──┐
            │ static/media│           │ sayt + admin + Redis HTML kesh│  │
            └────────────┘           └──────────────────────────────┘  │
 Telegram ◄──► bot (aiogram) ───────────────┐                           ├──► PostgreSQL
                                            ├──► Valkey (kesh, navbat) ◄┤
               worker ◄─────────────────────┘   media, notify, kanal    │
                 └──────────── media volume (WebP/MP4) ◄────────────────┘
```

## Yuklama testi (2 vCPU, Locust)

| Ssenariy | Natija |
|---|---|
| **1000 ta bir vaqtdagi tashrifchi** (sahifalar orasida 1–3 soniya) | 470 so'rov/s, mediana **2 ms**, p99 **84 ms**, server xatosi **0** |
| Maksimal o'tkazuvchanlik (kutishsiz) | ~1750 so'rov/s, server xatosi 0 |

Bunga uchta mexanizm erishtiradi: tayyor HTML Redis'da saqlanadi; kesh eskirganda sahifani faqat bitta jarayon quradi
(single-flight lock); baza ulanishi render paytida band bo'lib turmaydi. Statik va media fayllarni Python'ga yetkazmasdan Caddy beradi.

## Serverga o'rnatish (Ubuntu 24.04, 2 vCPU / 4 GB)

```bash
# 1. Docker
curl -fsSL https://get.docker.com | sh

# 2. Loyiha
git clone <repo> /opt/nihol_estatebot && cd /opt/nihol_estatebot
cp .env.example .env
nano .env        # DOMAIN, BASE_URL, POSTGRES_PASSWORD, SECRET_KEY

# 3. Ishga tushirish (migratsiyalar avtomatik bajariladi)
docker compose up -d --build

# 4. Birinchi admin
docker compose exec web python -m nihol.cli create-admin admin "Ism Familiya"
```

Domen DNS'i (A yozuv) server IP'siga yo'naltirilgan bo'lishi kerak. Caddy SSL sertifikatni o'zi oladi.

So'ng `https://DOMAIN/admin` → **Sozlamalar** bo'limida quyidagilarni kiriting:
1. **Bot token** (@BotFather'dan). Saqlanishi bilan bot o'zi qayta ishga tushadi.
2. **Bot username**, **kanal** (botni kanalga admin qiling), **admin guruh ID**.
3. **Agentlar** bo'limida xodimlarni ularning Telegram ID'si bilan qo'shing.

### Zaxira nusxa
```bash
chmod +x scripts/backup.sh
echo '15 3 * * * root /opt/nihol_estatebot/scripts/backup.sh >> /var/log/nihol-backup.log 2>&1' > /etc/cron.d/nihol-backup
```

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
- Valkey xotira chegarasi 128 MB. To'lganda faqat kesh kalitlari o'chadi, navbatlardagi ma'lumotlar saqlanib qoladi.

## Lokal ishlab chiqish

```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env   # DATABASE_URL, REDIS_URL, DEBUG=true
export PYTHONPATH=src
alembic upgrade head
python -m nihol.cli demo                         # 24 ta namunaviy e'lon
uvicorn nihol.web.app:app --reload               # sayt: http://localhost:8000
python -m nihol.bot.main                         # bot
python -m nihol.worker.main                      # worker
python tests/test_bot_flow.py                    # bot+worker oqimi testi (Telegramsiz)
```

## Keyingi bosqichlar

- Saytning rus tilidagi versiyasi
- Admin panelda e'lonni tahrirlash (hozir e'lonlar bot orqali qo'shiladi)
- Botda agent kalendari: kunlik ko'rsatuvlar ro'yxati
- Media'ni tashqi S3'ga ko'chirish (kod S3-mos tuzilmaga tayyor)
