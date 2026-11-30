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
    "draft": "Qoralama", "moderation": "Tekshiruvda", "published": "Sotuvda",
    "reserved": "Bron qilingan", "sold": "Sotildi", "archived": "Arxiv",
}
SORTS = {
    "new": Property.published_at.desc().nulls_last(),
    "cheap": Property.price_usd.asc(),
    "expensive": Property.price_usd.desc(),
    "popular": Property.views_count.desc(),
}


@dataclass
class Filters:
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
        return cls(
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


def specs(p: Property) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = [("Turi", TYPE_LABELS.get(p.prop_type, p.prop_type)), ("Tuman", p.district)]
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
    if p.mortgage:
        rows.append(("Ipoteka", "Mumkin"))
    return rows


def caption(p: Property, site_url: str, with_link: bool = True) -> str:
    """Telegram (bot va kanal) uchun HTML caption. 1024 belgidan oshmaydi."""
    from html import escape

    lines = [f"<b>🏠 {escape(headline(p))}</b>", ""]
    for k, v in specs(p)[2:]:
        lines.append(f"▫️ {k}: <b>{escape(v)}</b>")
    price = f"💰 <b>{money(p.price_usd)} $</b>"
    if p.price_negotiable:
        price += " (kelishiladi)"
    lines += ["", price]
    if p.status == "reserved":
        lines.append("⏳ <i>Bron qilingan</i>")
    if p.description:
        desc = escape(p.description.strip())
        lines += ["", desc[:400] + ("…" if len(desc) > 400 else "")]
    lines += ["", f"🆔 #{p.id}"]
    if with_link:
        lines.append(f'🌐 <a href="{site_url}/uy/{p.id}">Saytda ko\'rish</a>')
    return "\n".join(lines)[:1024]
