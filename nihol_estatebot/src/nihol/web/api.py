"""REST API v1 — boshqa tizimlar bilan ma'lumot almashish (sayt quruvchilar, 1C, reklama, boshqa CRM).

Hujjat: /api/docs (Swagger), /api/openapi.json.
Kirish: `Authorization: Bearer nk_...` yoki `X-API-Key: nk_...` sarlavhasi (kalit admin panel -> API bo'limida).
Limit: har kalitga daqiqasiga 120 so'rov.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol import __version__
from nihol.cache import kv_incr
from nihol.db import get_session
from nihol.models import ApiKey, Lead, Property
from nihol.services import catalog, kpi
from nihol.services.integrations import SCOPES, lead_data, property_public, verify_key
from nihol.services.leads import STAGE_LABELS, create_lead, month_bounds, normalize_phone, set_stage

RATE_PER_MIN = 120

api = FastAPI(
    title="Nihol Estate API", version=__version__,
    description="E'lonlar, lidlar va KPI. Kalitni admin panel → «API va integratsiya» bo'limida yarating.\n\n"
                "Kirish: `Authorization: Bearer nk_...`. Webhooklar `X-Nihol-Signature: sha256=<HMAC-SHA256(body)>` "
                "bilan imzolanadi.",
    docs_url="/docs", redoc_url=None, openapi_url="/openapi.json",
)


async def require_key(authorization: str | None = Header(None), x_api_key: str | None = Header(None),
                      s: AsyncSession = Depends(get_session)) -> ApiKey:
    raw = x_api_key or (authorization[7:] if authorization and authorization.lower().startswith("bearer ") else None)
    key = await verify_key(s, raw) if raw else None
    if not key:
        raise HTTPException(401, "API kaliti noto'g'ri yoki o'chirilgan", headers={"WWW-Authenticate": "Bearer"})
    minute = datetime.now(UTC).strftime("%Y%m%d%H%M")
    if await kv_incr(f"rl:api:{key.id}:{minute}", ttl=70) > RATE_PER_MIN:
        raise HTTPException(429, f"Limit: daqiqasiga {RATE_PER_MIN} so'rov")
    now = datetime.now(UTC)
    key.requests_count = (key.requests_count or 0) + 1
    if not key.last_used_at or now - key.last_used_at > timedelta(minutes=5):  # har so'rovda yozmaslik uchun
        key.last_used_at = now
        await s.commit()
    return key


def scope(name: str):
    async def check(key: ApiKey = Depends(require_key)) -> ApiKey:
        if name not in (key.scopes or []):
            raise HTTPException(403, f"Kalitda «{name}» ruxsati yo'q ({SCOPES[name]})")
        return key
    return check


class LeadIn(BaseModel):
    phone: str = Field(..., examples=["+998901234567"], description="O'zbekiston raqami")
    name: str | None = Field(None, max_length=120)
    note: str | None = Field(None, max_length=1000, description="Murojaat matni")
    property_id: int | None = Field(None, description="Qaysi e'longa qiziqqan")
    kind: Literal["buy", "sell"] = "buy"
    budget_usd: int | None = None
    external_id: str | None = Field(None, max_length=64, description="Sizning tizimingizdagi ID (takrorlanmaslik uchun)")


class LeadPatch(BaseModel):
    stage: Literal["new", "contacted", "viewing", "negotiation", "won", "lost"]
    deal_amount_usd: int | None = None
    lost_reason: str | None = Field(None, max_length=32)


@api.get("/v1/properties", tags=["E'lonlar"], summary="E'lonlar ro'yxati (filtr bilan)")
async def list_properties(
    deal: Literal["sale", "rent"] | None = None, type: str | None = None, district: str | None = None,
    rooms: int | None = Query(None, ge=1, le=10), price_min: int | None = None, price_max: int | None = None,
    sort: Literal["new", "cheap", "expensive", "popular"] = "new",
    page: int = Query(1, ge=1, le=1000), per_page: int = Query(20, ge=1, le=100),
    _: ApiKey = Depends(scope("properties:read")), s: AsyncSession = Depends(get_session),
):
    f = catalog.Filters(deal=deal, type=type if type in catalog.TYPE_LABELS else None, district=district,
                        rooms=rooms, price_min=price_min, price_max=price_max, sort=sort)
    items, total = await catalog.search(s, f, page=page, per_page=per_page)
    return {"total": total, "page": page, "per_page": per_page, "items": [property_public(p) for p in items]}


@api.get("/v1/properties/{prop_id}", tags=["E'lonlar"], summary="Bitta e'lon")
async def get_property(prop_id: int, _: ApiKey = Depends(scope("properties:read")), s: AsyncSession = Depends(get_session)):
    p = await catalog.get_public(s, prop_id)
    if not p:
        raise HTTPException(404, "E'lon topilmadi")
    return property_public(p)


@api.post("/v1/leads", tags=["Lidlar"], status_code=201, summary="Lid (mijoz murojaati) qo'shish")
async def add_lead(body: LeadIn, _: ApiKey = Depends(scope("leads:write")), s: AsyncSession = Depends(get_session)):
    phone = normalize_phone(body.phone)
    if not phone:
        raise HTTPException(422, "Telefon raqam noto'g'ri. Masalan: +998901234567")
    if body.external_id:  # bir xil murojaat ikki marta kelsa — yangi lid ochilmaydi
        dup = (await s.execute(select(Lead).where(Lead.source == "api", Lead.phone == phone,
                                                  Lead.created_at > datetime.now(UTC) - timedelta(days=1)))).unique().scalars()
        for lead in dup:
            if (lead.payload or {}).get("external_id") == body.external_id:
                return {**lead_data(lead), "duplicate": True}
    if body.property_id and not await s.get(Property, body.property_id):
        raise HTTPException(422, "property_id bo'yicha e'lon topilmadi")
    lead = await create_lead(s, phone=phone, name=body.name, source="api", kind=body.kind, property_id=body.property_id,
                             note=body.note, payload={"external_id": body.external_id} if body.external_id else None)
    if body.budget_usd:
        lead.budget_usd = body.budget_usd
        await s.commit()
    return lead_data(lead)


@api.get("/v1/leads", tags=["Lidlar"], summary="Lidlar (o'zgarganlari, sahifalab)")
async def list_leads(
    stage: str | None = None, updated_since: datetime | None = Query(None, description="ISO vaqt, masalan 2026-11-30T00:00:00Z"),
    limit: int = Query(100, ge=1, le=500), _: ApiKey = Depends(scope("leads:read")), s: AsyncSession = Depends(get_session),
):
    stmt = select(Lead).order_by(Lead.updated_at.desc()).limit(limit)
    if stage in STAGE_LABELS:
        stmt = stmt.where(Lead.stage == stage)
    if updated_since:
        stmt = stmt.where(Lead.updated_at >= updated_since)
    return {"items": [lead_data(lead) for lead in (await s.execute(stmt)).unique().scalars()]}


@api.patch("/v1/leads/{lead_id}", tags=["Lidlar"], summary="Lid bosqichini o'zgartirish")
async def patch_lead(lead_id: int, body: LeadPatch, _: ApiKey = Depends(scope("leads:write")),
                     s: AsyncSession = Depends(get_session)):
    lead = await s.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404, "Lid topilmadi")
    await set_stage(s, lead, body.stage, None, body.deal_amount_usd, body.lost_reason)
    return lead_data(lead)


@api.get("/v1/stats/kpi", tags=["Statistika"], summary="Shu oy xodimlar KPI va voronka")
async def stats_kpi(_: ApiKey = Depends(scope("stats:read")), s: AsyncSession = Depends(get_session)):
    start, end = month_bounds()
    rows = await kpi.agent_kpis(s, start, end)
    return {
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "funnel": await kpi.funnel(s, start, end),
        "agents": [{k: v for k, v in r.items() if k not in ("agent", "components")} | {
            "agent_id": r["agent"].id, "agent": r["agent"].full_name} for r in rows],
    }


@api.get("/v1/ping", tags=["Tizim"], summary="Kalitni tekshirish")
async def ping(key: ApiKey = Depends(require_key)):
    return {"ok": True, "key": key.name, "scopes": key.scopes}
