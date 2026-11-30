"""Integratsiya: API kalitlari, webhook hodisalari va tashqi tizimlarga beriladigan ma'lumot shakli.

Kalit ko'rinishi: nk_<prefiks>_<maxfiy qism>. Bazada faqat SHA-256 xeshi saqlanadi — kalit bir marta,
yaratilgan paytda ko'rsatiladi. Webhook so'rovi `X-Nihol-Signature: sha256=<HMAC>` sarlavhasi bilan imzolanadi,
qabul qiluvchi tomon uni o'z sirri bilan tekshiradi.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.cache import Q_WEBHOOK, enqueue
from nihol.config import get_env
from nihol.db import session_scope
from nihol.models import ApiKey, Lead, Property, Webhook
from nihol.services import catalog

SCOPES = {
    "properties:read": "E'lonlarni o'qish (ochiq ma'lumot)",
    "leads:write": "Lid (mijoz murojaati) qo'shish va bosqichini o'zgartirish",
    "leads:read": "Lidlarni o'qish (telefon raqamlari bilan — ehtiyot bo'ling)",
    "stats:read": "KPI va tahlil ko'rsatkichlari",
}
EVENTS = {
    "lead.created": "Yangi lid tushdi",
    "lead.stage_changed": "Lid bosqichi o'zgardi (bitim, rad va h.k.)",
    "property.published": "E'lon sotuvga/ijaraga chiqdi",
    "property.status_changed": "E'lon holati o'zgardi (bron, sotildi, arxiv)",
}


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> tuple[str, str]:
    """(to'liq kalit, prefiks)."""
    prefix = secrets.token_hex(4)
    return f"nk_{prefix}_{secrets.token_urlsafe(24)}", prefix


async def verify_key(s: AsyncSession, raw: str) -> ApiKey | None:
    parts = raw.strip().split("_", 2)
    if len(parts) < 3 or parts[0] != "nk":
        return None
    key = (await s.execute(select(ApiKey).where(ApiKey.prefix == parts[1], ApiKey.is_active.is_(True)))).scalars().first()
    if not key or not hmac.compare_digest(key.key_hash, hash_key(raw.strip())):
        return None
    return key


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


# ---------- Ma'lumot shakli (API va webhook uchun bir xil) ----------

def _iso(obj, attr: str) -> str | None:
    """Faqat yuklangan qiymat (commit'dan keyin bazada yangilanadigan ustunni async'da qayta so'ramaslik uchun)."""
    v = obj.__dict__.get(attr)
    return v.isoformat() if v else None


def property_public(p: Property) -> dict:
    """Ochiq ma'lumot: egasining ismi/telefoni va aniq manzil BERILMAYDI."""
    base = get_env().base_url
    photos = [m for m in p.media if m.kind == "photo" and m.status == "ready"]
    videos = [m for m in p.media if m.kind == "video" and m.status == "ready"]
    return {
        "id": p.id, "url": f"{base}/uy/{p.id}", "deal": p.deal, "type": p.prop_type, "status": p.status,
        "title": catalog.headline(p), "district": p.district, "landmark": p.landmark,
        "lat": p.lat, "lng": p.lng, "rooms": p.rooms, "area_m2": p.area_m2, "land_sotix": p.land_sotix,
        "floor": p.floor, "floors_total": p.floors_total, "is_new_building": p.is_new_building,
        "condition": p.condition, "furnished": p.furnished, "price_usd": p.price_usd,
        "price_period": "month" if p.deal == "rent" else None, "price_negotiable": p.price_negotiable,
        "mortgage": p.mortgage, "deposit_usd": p.deposit_usd, "min_term_months": p.min_term_months,
        "utilities_included": p.utilities_included, "pets_allowed": p.pets_allowed,
        "description": p.description,
        "photos": [f"{base}{m.url('lg')}" for m in photos], "videos": [f"{base}{m.url('video')}" for m in videos],
        "published_at": _iso(p, "published_at"), "updated_at": _iso(p, "updated_at"),
    }


def lead_data(lead: Lead) -> dict:
    return {
        "id": lead.id, "kind": lead.kind, "stage": lead.stage, "source": lead.source, "name": lead.name,
        "phone": lead.phone, "note": lead.note, "property_id": lead.property_id, "agent_id": lead.agent_id,
        "budget_usd": lead.budget_usd, "deal_amount_usd": lead.deal_amount_usd, "lost_reason": lead.lost_reason,
        "created_at": _iso(lead, "created_at"), "closed_at": _iso(lead, "closed_at"),
    }


# ---------- Webhook hodisalari ----------

_hooks_cache: tuple[float, list[tuple[int, list]]] = (0.0, [])


async def emit(event: str, data: dict) -> None:
    """Hodisani obuna bo'lgan webhooklarga navbat orqali yuboradi (worker POST qiladi, qayta urinadi)."""
    global _hooks_cache
    at, hooks = _hooks_cache
    if time.monotonic() - at > 30:
        async with session_scope() as s:
            hooks = [(h.id, h.events or []) for h in
                     (await s.execute(select(Webhook).where(Webhook.is_active.is_(True)))).scalars()]
        _hooks_cache = (time.monotonic(), hooks)
    for hook_id, events in hooks:
        if event in events:
            await enqueue(Q_WEBHOOK, {"webhook_id": hook_id, "event": event, "data": data,
                                      "ts": datetime.now(UTC).isoformat()})


def forget_hooks_cache() -> None:
    global _hooks_cache
    _hooks_cache = (0.0, [])


async def property_event(p: Property, old_status: str | None) -> None:
    """E'lon holati o'zgarganda: sotuvga chiqsa property.published, boshqa holatlarda property.status_changed."""
    if old_status == p.status:
        return
    event = "property.published" if p.status == "published" and old_status in (None, "draft", "moderation") \
        else "property.status_changed"
    await emit(event, {**property_public(p), "old_status": old_status})
