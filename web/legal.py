"""
Maxfiylik siyosati va Foydalanish shartlari - statik, faqat o'qish uchun
sahifalar. Bular ASOSAN Google OAuth ("Sign in with Google") consent
ekrani uchun majburiy ommaviy havolalar sifatida qo'shildi (Google Cloud
Console'ning "Branding" bo'limi bu ikkala havolani so'raydi), lekin har
qanday foydalanuvchi uchun ham ochiq va foydali.
"""
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from common.config import CHANNEL_USERNAME
from web.render import DEFAULT_LANG, get_lang, render_footer, render_head, render_header

router = APIRouter()

_CONTACT_LINE = f'<a href="https://t.me/{CHANNEL_USERNAME}" target="_blank" rel="noopener">@{CHANNEL_USERNAME}</a>' if CHANNEL_USERNAME else "Telegram kanalimiz"


def _legal_page(title: str, path: str, body_html: str) -> str:
    lang = DEFAULT_LANG
    head = render_head(title, title, path, lang=lang, noindex=False)
    body = f"""<body>
{render_header(lang, path)}
<main class="wrap legal-page">
  <h1 class="legal-title">{title}</h1>
  <div class="legal-updated">Oxirgi yangilanish: 2026-yil dekabr</div>
  <div class="legal-body">
{body_html}
  </div>
</main>
{render_footer(lang)}
</body>"""
    return f"<!DOCTYPE html><html lang='uz'>{head}{body}</html>"


@router.get("/maxfiylik-siyosati", response_class=HTMLResponse)
def privacy_policy():
    body_html = f"""
    <p>"Ijaraga Uylar Maklersiz" (Telegram bot: <b>@Ijaraga_uylarUzbot</b> va
    shu sayt) foydalanuvchilarining shaxsiy ma'lumotlarini qanday to'plashi,
    ishlatishi va saqlashi haqida ushbu hujjat ma'lumot beradi.</p>

    <h2>1. Qanday ma'lumotlar to'planadi</h2>
    <ul>
      <li>Telegram orqali kirganda: foydalanuvchi ID, ism, foydalanuvchi
      nomi (username) - Telegram'ning o'zi tomonidan taqdim etiladi.</li>
      <li>Google orqali kirganda: ism va email manzil - Google'ning o'zi
      tomonidan, faqat sizning roziligingiz bilan taqdim etiladi.</li>
      <li>E'lon joylashtirganda: telefon raqami, manzil, narx, rasmlar va
      e'lon matni - buni siz o'zingiz kiritasiz.</li>
      <li>Sayt ishlashini yaxshilash uchun texnik ma'lumotlar (sahifa
      tashriflari, qurilma turi) - shaxsni aniqlovchi tarzda emas.</li>
    </ul>

    <h2>2. Ma'lumotlar nima uchun ishlatiladi</h2>
    <ul>
      <li>Ijara e'lonlarini saytda va Telegram kanalida ko'rsatish uchun.</li>
      <li>Uy egasi va ijarachini bir-biri bilan bog'lash uchun (masalan,
      telefon raqamini ko'rsatish orqali).</li>
      <li>Shaxsiy kabinetga kirish va o'z e'lonlaringizni boshqarish
      uchun.</li>
      <li>Firibgarlikning oldini olish (bloklangan raqamlarni tekshirish)
      uchun.</li>
    </ul>

    <h2>3. Ma'lumotlar kim bilan baham ko'riladi</h2>
    <p>Sizning shaxsiy ma'lumotlaringiz (telefon raqami, ism) UCHINCHI
    TOMONLARGA sotilmaydi va reklama maqsadida berilmaydi. E'londa
    ko'rsatilgan ma'lumotlar (manzil, narx, telefon) - e'lon tabiatiga
    ko'ra ommaviy ko'rinadi, chunki bu ijara e'loni xizmati.</p>

    <h2>4. Ma'lumotlarni saqlash va o'chirish</h2>
    <p>Ma'lumotlar xizmat ko'rsatish davomida saqlanadi. O'z
    ma'lumotlaringizni o'chirishni so'rash uchun {_CONTACT_LINE} orqali
    murojaat qiling.</p>

    <h2>5. Cookie va sessiya</h2>
    <p>Saytga Telegram yoki Google orqali kirganingizda, brauzeringizda
    faqat kirishni "eslab qolish" uchun texnik sessiya cookie
    saqlanadi - reklama maqsadidagi kuzatuv cookie'lari ishlatilmaydi.</p>

    <h2>6. Bog'lanish</h2>
    <p>Savollaringiz bo'lsa, {_CONTACT_LINE} orqali murojaat qiling.</p>
    """
    return HTMLResponse(_legal_page("Maxfiylik siyosati", "/maxfiylik-siyosati", body_html))


@router.get("/foydalanish-shartlari", response_class=HTMLResponse)
def terms_of_service():
    body_html = f"""
    <p>Ushbu sahifa "Ijaraga Uylar Maklersiz" xizmatidan (Telegram bot
    <b>@Ijaraga_uylarUzbot</b> va shu sayt) foydalanish shartlarini
    belgilaydi. Xizmatdan foydalanish orqali siz quyidagi shartlarga
    rozilik bildirasiz.</p>

    <h2>1. Xizmat tavsifi</h2>
    <p>Xizmat - Toshkent shahrida uy-joy ijarasi bo'yicha e'lonlarni
    maklersiz, bevosita uy egasi bilan ijarachini bog'laydigan platforma.
    Biz ijara shartnomasining tarafi emasmiz va kelishuvlar uchun
    javobgar emasmiz.</p>

    <h2>2. Foydalanuvchi majburiyatlari</h2>
    <ul>
      <li>E'londa faqat haqiqiy va to'g'ri ma'lumot kiritish.</li>
      <li>Firibgarlik, soxta e'lon yoki boshqa huquqlarni buzadigan
      harakatlardan saqlanish.</li>
      <li>Boshqa foydalanuvchilarning shaxsiy ma'lumotlaridan suiiste'mol
      qilmaslik.</li>
    </ul>

    <h2>3. To'lovlar</h2>
    <p>Ba'zi xizmatlar (masalan, "Limit", tezkor e'lon, cheklovsiz
    ko'rish) pullik bo'lishi mumkin - narxlar bot/sayt ichida aniq
    ko'rsatiladi. To'lov qilingandan so'ng xizmat taqdim etiladi;
    qaytarish masalalari bo'yicha {_CONTACT_LINE} orqali murojaat qiling.</p>

    <h2>4. Javobgarlikni cheklash</h2>
    <p>Biz e'lonlar mazmuni (narx, manzil, holat)ning aniqligiga kafolat
    bermaymiz - bu ma'lumotlar e'lon beruvchi tomonidan kiritiladi.
    Shubhali e'lon yoki telefon raqamini sayt orqali tekshirishingiz
    mumkin.</p>

    <h2>5. Shartlarning o'zgarishi</h2>
    <p>Ushbu shartlar vaqti-vaqti bilan yangilanishi mumkin; muhim
    o'zgarishlar haqida Telegram kanalimiz orqali xabar beramiz.</p>

    <h2>6. Bog'lanish</h2>
    <p>Savollaringiz bo'lsa, {_CONTACT_LINE} orqali murojaat qiling.</p>
    """
    return HTMLResponse(_legal_page("Foydalanish shartlari", "/foydalanish-shartlari", body_html))
