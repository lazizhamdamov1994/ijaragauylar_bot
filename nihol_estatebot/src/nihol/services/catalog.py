"""E'lonlarni qidirish, filtrlash va matn ko'rinishiga keltirish (sayt, bot va kanal uchun umumiy)."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.models import Property, PropertyStatus, PropertyType

PUBLIC_STATUSES = (PropertyStatus.published.value, PropertyStatus.reserved.value)

TYPE_LABELS = {
    PropertyType.apartment.value: "Kvartira",
    PropertyType.house.value: "Hovli uy",
    PropertyType.land.value: "Yer uchastka",
    PropertyType.commercial.value: "Tijorat binosi",
}
STATUS_LABELS = {
    "draft": "Qoralama", "moderation": "Tekshiruvda", "published": "Faol",
    "reserved": "Bron qilingan", "sold": "Sotildi / ijaraga berildi", "archived": "Arxiv",
}
DEAL_LABELS = {"sale": "Sotuv", "rent": "Ijara"}


def status_label(p) -> str:
    """E'lon holati bitim turiga mos: sotuvda "Sotildi", ijarada "Ijaraga berildi"."""
    if p.status == "published":
        return "Ijarada" if p.deal == "rent" else "Sotuvda"
    if p.status == "sold":
        return "Ijaraga berildi" if p.deal == "rent" else "Sotildi"
    return STATUS_LABELS.get(p.status, p.status)
SORTS = {
    "new": Property.published_at.desc().nulls_last(),
    "cheap": Property.price_usd.asc(),
    "expensive": Property.price_usd.desc(),
    "popular": Property.views_count.desc(),
}


@dataclass
class Filters:
    deal: str | None = None           # sale | rent | None (ikkalasi)
    type: str | None = None
    district: str | None = None
    rooms: int | None = None          # 4 = "4 va undan ko'p"
    price_min: int | None = None
    price_max: int | None = None
    mortgage: bool = False
    sort: str = "new"

    @classmethod
    def from_query(cls, q: dict) -> Filters:
        def num(key: str) -> int | None:
            v = str(q.get(key) or "").replace(" ", "")
            return int(v) if v.isdigit() else None

        t = q.get("type")
        d = q.get("deal")
        return cls(
            deal=d if d in DEAL_LABELS else None,
            type=t if t in TYPE_LABELS else None,
            district=(q.get("district") or None),
            rooms=num("rooms"),
            price_min=num("price_min"),
            price_max=num("price_max"),
            mortgage=q.get("mortgage") in ("1", "on", "true"),
            sort=q.get("sort") if q.get("sort") in SORTS else "new",
        )

    def cache_key(self) -> str:
        return ":".join(f"{k}={v}" for k, v in asdict(self).items() if v not in (None, False))


def _apply(stmt, f: Filters):
    stmt = stmt.where(Property.status.in_(PUBLIC_STATUSES))
    if f.deal:
        stmt = stmt.where(Property.deal == f.deal)
    if f.type:
        stmt = stmt.where(Property.prop_type == f.type)
    if f.district:
        stmt = stmt.where(Property.district == f.district)
    if f.rooms:
        stmt = stmt.where(Property.rooms >= 4) if f.rooms >= 4 else stmt.where(Property.rooms == f.rooms)
    if f.price_min:
        stmt = stmt.where(Property.price_usd >= f.price_min)
    if f.price_max:
        stmt = stmt.where(Property.price_usd <= f.price_max)
    if f.mortgage:
        stmt = stmt.where(Property.mortgage.is_(True))
    return stmt


def matches(f: Filters, p: Property) -> bool:
    """Obuna (saqlangan qidiruv) yangi e'longa mosmi — _apply bilan bir xil mantiq, xotirada."""
    return ((not f.deal or p.deal == f.deal) and (not f.type or p.prop_type == f.type)
            and (not f.district or p.district == f.district)
            and (not f.rooms or (p.rooms or 0) == f.rooms or (f.rooms >= 4 and (p.rooms or 0) >= 4))
            and (not f.price_max or p.price_usd <= f.price_max) and (not f.price_min or p.price_usd >= f.price_min)
            and (not f.mortgage or p.mortgage))


async def search(s: AsyncSession, f: Filters, page: int = 1, per_page: int = 12) -> tuple[list[Property], int]:
    total = (await s.execute(_apply(select(func.count(Property.id)), f))).scalar_one()
    stmt = _apply(select(Property), f).order_by(SORTS[f.sort], Property.id.desc())
    stmt = stmt.offset((max(page, 1) - 1) * per_page).limit(per_page)
    items = list((await s.execute(stmt)).unique().scalars())
    return items, total


async def get_public(s: AsyncSession, prop_id: int) -> Property | None:
    p = await s.get(Property, prop_id)
    return p if p and p.status in PUBLIC_STATUSES + ("sold",) else None


async def add_view(s: AsyncSession, prop_id: int) -> None:
    await s.execute(update(Property).where(Property.id == prop_id).values(views_count=Property.views_count + 1))
    await s.commit()


def price_text(p: Property) -> str:
    """'85 000 $' yoki ijarada '500 $ / oy'."""
    return f"{money(p.price_usd)} $" + (" / oy" if p.deal == "rent" else "")


async def stats(s: AsyncSession) -> dict:
    rows = (await s.execute(
        select(Property.status, func.count()).group_by(Property.status)
    )).all()
    return {status: n for status, n in rows}


# ---------- Ko'rinish (format) ----------

def money(v: int | None) -> str:
    return f"{v:,}".replace(",", " ") if v else "—"


def slugify(text: str) -> str:
    text = text.lower().replace("'", "").replace("ʻ", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60] or "uy"


def headline(p: Property) -> str:
    """Masalan: '3 xonali kvartira, Chilonzor'."""
    parts = []
    if p.rooms and p.prop_type in ("apartment", "house"):
        parts.append(f"{p.rooms} xonali")
    parts.append(TYPE_LABELS.get(p.prop_type, "").lower())
    return f"{' '.join(parts).capitalize()}, {p.district}"


def yes_no(v: bool | None, yes: str = "Ha", no: str = "Yo'q") -> str:
    return yes if v else no


def specs(p: Property) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = [("Turi", TYPE_LABELS.get(p.prop_type, p.prop_type)), ("Tuman", p.district),
                                   ("Bitim", DEAL_LABELS.get(p.deal, p.deal))]
    if p.landmark:
        rows.append(("Mo'ljal", p.landmark))
    if p.rooms:
        rows.append(("Xonalar", str(p.rooms)))
    if p.area_m2:
        rows.append(("Maydon", f"{p.area_m2:g} m²"))
    if p.land_sotix:
        rows.append(("Yer", f"{p.land_sotix:g} sotix"))
    if p.floor and p.floors_total:
        rows.append(("Qavat", f"{p.floor} / {p.floors_total}"))
    if p.is_new_building is not None:
        rows.append(("Bino", "Yangi qurilgan" if p.is_new_building else "Ikkilamchi bozor"))
    if p.condition:
        rows.append(("Holati", p.condition))
    if p.furnished is not None:
        rows.append(("Mebel", yes_no(p.furnished, "Mebel bilan", "Mebelsiz")))
    if p.deal == "rent":
        if p.deposit_usd is not None:
            rows.append(("Depozit", f"{money(p.deposit_usd)} $" if p.deposit_usd else "Yo'q"))
        if p.min_term_months:
            rows.append(("Minimal muddat", f"{p.min_term_months} oy"))
        if p.utilities_included is not None:
            rows.append(("Kommunal to'lovlar", yes_no(p.utilities_included, "Narxga kiritilgan", "Alohida to'lanadi")))
        if p.pets_allowed is not None:
            rows.append(("Uy hayvonlari", yes_no(p.pets_allowed, "Mumkin", "Mumkin emas")))
    elif p.mortgage:
        rows.append(("Ipoteka", "Mumkin"))
    return rows


def _tag(text: str) -> str:
    """Heshteg uchun: bo'sh joy va tutuq belgilarsiz."""
    return "#" + re.sub(r"[^\w]", "", text.replace("'", "").replace("ʻ", "").replace("’", ""))


def post_lines(p: Property, st: dict | None = None, desc_limit: int = 700) -> list[str]:
    """Professional e'lon matni qatorlari (kanal, bot va webhook uchun umumiy shablon)."""
    from html import escape as _esc

    def escape(t: str) -> str:  # apostrof (Evro ta'mir) &#x27; bo'lib qolmasin
        return _esc(t, quote=False)

    st = st or {}
    lines: list[str] = []
    if p.status == "sold":
        lines += ["✅ <b>" + ("IJARAGA BERILDI" if p.deal == "rent" else "SOTILDI") + "</b>", ""]
    elif p.status == "reserved":
        lines += ["⏳ <b>BRON QILINGAN</b>", ""]
    tag = "🔑 IJARAGA BERILADI" if p.deal == "rent" else "🏷 SOTILADI"
    lines += [f"<b>{tag}</b>", f"🏠 <b>{escape(headline(p).replace(', ', ' — ', 1))}</b>", ""]

    place = f"{p.district} tumani" if p.district and "viloyat" not in p.district.lower() else (p.district or "")
    if p.landmark:
        place += f", {p.landmark}"
    lines.append(f"📍 <b>Manzil:</b> {escape(place)}")
    if p.rooms:
        lines.append(f"🚪 <b>Xonalar:</b> {p.rooms} ta")
    if p.floor and p.floors_total:
        lines.append(f"🏢 <b>Qavat:</b> {p.floor} / {p.floors_total}")
    area = []
    if p.area_m2:
        area.append(f"{p.area_m2:g} m²".replace(".", ","))
    if p.land_sotix:
        area.append(f"{p.land_sotix:g} sotix yer".replace(".", ","))
    if area:
        lines.append(f"📐 <b>Maydon:</b> {' · '.join(area)}")
    if p.is_new_building is not None:
        lines.append(f"🏗 <b>Bino:</b> {'Yangi qurilgan' if p.is_new_building else 'Ikkilamchi bozor'}")
    if p.condition:
        lines.append(f"✨ <b>Holati:</b> {escape(p.condition)}")
    if p.furnished is not None:
        lines.append(f"🛋 <b>Mebel:</b> {'mebel va jihozlar bilan' if p.furnished else 'mebelsiz'}")
    if p.deal == "rent":
        if p.deposit_usd is not None:
            lines.append(f"🔐 <b>Depozit:</b> {money(p.deposit_usd) + ' $' if p.deposit_usd else 'talab qilinmaydi'}")
        if p.min_term_months:
            lines.append(f"⏳ <b>Muddat:</b> kamida {p.min_term_months} oy")
        if p.utilities_included is not None:
            lines.append(f"💡 <b>Kommunal:</b> {"narxga kiritilgan" if p.utilities_included else "alohida to'lanadi"}")
        if p.pets_allowed is not None:
            lines.append(f"🐾 <b>Uy hayvonlari:</b> {'mumkin' if p.pets_allowed else 'mumkin emas'}")
    elif p.mortgage:
        lines.append("🏦 <b>Ipoteka:</b> mumkin")

    if p.description and desc_limit:
        desc = escape(p.description.strip())
        lines += ["", desc[:desc_limit] + ("…" if len(desc) > desc_limit else "")]

    price = f"💰 <b>Narxi: {price_text(p)}</b>" + (" · kelishiladi" if p.price_negotiable else "")
    lines += ["", price]
    rate = st.get("usd_rate") or 0
    if rate:
        lines.append(f"💵 ≈ {money(p.price_usd * rate)} so'm" + (" / oy" if p.deal == "rent" else ""))
    if p.deal == "sale" and p.area_m2 and p.prop_type == "apartment":
        lines.append(f"📊 1 m² = {money(round(p.price_usd / p.area_m2))} $")

    contact = " · ".join(x for x in (st.get("contact_phone"), st.get("site_name")) if x)
    if contact:
        lines += ["", f"☎️ {escape(contact)}"]
    tags = [_tag(p.district or ""), _tag(TYPE_LABELS.get(p.prop_type, "")), "#ijara" if p.deal == "rent" else "#sotuv"]
    if p.rooms:
        tags.insert(1, f"#{p.rooms}xonali")
    if p.id:
        tags.append(f"#uy{p.id}")
    lines.append(" ".join(t for t in tags if len(t) > 1))
    return lines


def post_text(p: Property, st: dict | None = None) -> str:
    """Kanal posti matni (alohida xabar — 4096 belgigacha)."""
    return "\n".join(post_lines(p, st))[:4000]


def caption(p: Property, site_url: str, with_link: bool = True, st: dict | None = None) -> str:
    """Rasm osti matni (bot kartochkasi) — Telegram chegarasi 1024 belgi: sig'masa tavsif qisqartiriladi."""
    for limit in (400, 200, 0):
        lines = post_lines(p, st, desc_limit=limit)
        if with_link:
            lines.append(f'🌐 <a href="{site_url}/uy/{p.id}">Saytda ko\'rish</a>')
        text = "\n".join(lines)
        if len(text) <= 1024:
            return text
    return text[:1024]
