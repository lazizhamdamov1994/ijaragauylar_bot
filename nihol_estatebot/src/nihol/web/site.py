"""Ommaviy sayt: bosh sahifa, katalog, e'lon sahifasi, lid formasi, SEO."""
from __future__ import annotations

import asyncio
import time
from collections import Counter, OrderedDict
from datetime import UTC, datetime
from math import ceil

import orjson
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.cache import cache_get, cache_set, catalog_version, kv_incr
from nihol.config import get_env
from nihol.db import get_session, session_scope
from nihol.models import Property
from nihol.services import catalog, kpi
from nihol.services.leads import create_lead, normalize_phone
from nihol.services.settings import load_all
from nihol.web.app import templates

router = APIRouter()
PER_PAGE = 12
NOT_FOUND = b"__404__"


class _HtmlCache:
    """Tayyor HTML sahifalar keshi — har bir sayt jarayonining o'z xotirasida (Redis kerak emas).

    Kalitda katalog versiyasi bor: e'lon o'zgarsa (bump_catalog) eski sahifalar o'z-o'zidan eskiradi.
    Xotira to'lib ketmasligi uchun sahifalar soni cheklangan (eng eskisi o'chiriladi).
    """
    MAX_ITEMS = 2000

    def __init__(self) -> None:
        self._data: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}

    def get(self, key: str) -> bytes | None:
        item = self._data.get(key)
        if not item:
            return None
        if item[0] < time.monotonic():
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return item[1]

    def set(self, key: str, value: bytes, ttl: float) -> None:
        self._data[key] = (time.monotonic() + ttl, value)
        self._data.move_to_end(key)
        while len(self._data) > self.MAX_ITEMS:
            self._data.popitem(last=False)

    def lock(self, key: str) -> asyncio.Lock:
        if len(self._locks) > 5000:
            self._locks = {k: v for k, v in self._locks.items() if v.locked()}
        return self._locks.setdefault(key, asyncio.Lock())


html_cache = _HtmlCache()

# Ko'rishlar soni: har so'rovda bazaga yozmaslik uchun xotirada yig'iladi, flush_views() har 30 s bazaga yozadi
_views: Counter[int] = Counter()


async def flush_views() -> None:
    if not _views:
        return
    batch = dict(_views)
    _views.clear()
    async with session_scope() as s:
        for pid, n in batch.items():
            await s.execute(update(Property).where(Property.id == pid)
                            .values(views_count=Property.views_count + n))


async def _render_cached(request: Request, key: str, ttl: int, builder, session: AsyncSession | None = None) -> HTMLResponse:
    """Tayyor HTMLni keshlaydi (kalitda katalog versiyasi bor: e'lon o'zgarsa kesh yangilanadi).

    Kesh eskirgan paytda 1000 ta so'rov bir vaqtda bazaga yopirilmasligi uchun "single-flight":
    sahifani faqat bitta so'rov quradi, qolganlari shu natijani kutadi.
    Baza ulanishi render paytida band bo'lib turmaydi — darhol pool'ga qaytariladi.
    """
    full_key = f"{await catalog_version()}:{key}"
    html = html_cache.get(full_key)
    if html is None:
        async with html_cache.lock(full_key):
            html = html_cache.get(full_key)
            if html is None:
                try:
                    template, ctx = await builder()
                except HTTPException as e:
                    if e.status_code == 404:
                        html_cache.set(full_key, NOT_FOUND, 60)  # mavjud bo'lmagan sahifani ham keshlaymiz
                    raise
                finally:
                    if session is not None:
                        await session.close()
                ctx.update(request=request, site=await load_all(), base_url=get_env().base_url)
                html = templates.get_template(template).render(ctx).encode()
                html_cache.set(full_key, html, ttl)
    if html == NOT_FOUND:
        raise HTTPException(404)
    return HTMLResponse(html, headers={"Cache-Control": "public, max-age=30"})


@router.get("/", response_class=HTMLResponse)
async def home(request: Request, s: AsyncSession = Depends(get_session)):
    async def build():
        sale, sale_total = await catalog.search(s, catalog.Filters(deal="sale"), per_page=8)
        rent, rent_total = await catalog.search(s, catalog.Filters(deal="rent"), per_page=4)
        return "site/home.html", {"latest_sale": sale, "latest_rent": rent, "sale_total": sale_total, "rent_total": rent_total}
    return await _render_cached(request, "home", 120, build, s)


@router.get("/uylar", response_class=HTMLResponse)
async def listing(request: Request, page: int = 1, s: AsyncSession = Depends(get_session)):
    f = catalog.Filters.from_query(dict(request.query_params))
    page = max(1, min(page, 500))

    async def build():
        items, total = await catalog.search(s, f, page=page, per_page=PER_PAGE)
        qs = "&".join(f"{k}={v}" for k, v in request.query_params.items() if k != "page" and v)
        return "site/listing.html", {
            "items": items, "total": total, "f": f, "page": page,
            "pages": max(1, ceil(total / PER_PAGE)), "qs": qs,
        }
    return await _render_cached(request, f"list:{f.cache_key()}:p{page}", 120, build, s)


@router.get("/uy/{prop_id}", response_class=HTMLResponse)
async def detail(request: Request, prop_id: int, s: AsyncSession = Depends(get_session)):
    _views[prop_id] += 1

    async def build():
        p = await catalog.get_public(s, prop_id)
        if not p:
            raise HTTPException(404)
        similar, _ = await catalog.search(
            s, catalog.Filters(deal=p.deal, type=p.prop_type, district=p.district), per_page=5)
        similar = [x for x in similar if x.id != p.id][:4]
        return "site/detail.html", {"p": p, "similar": similar, "benchmark": await kpi.m2_benchmark(s, p)}
    return await _render_cached(request, f"uy:{prop_id}", 300, build, s)


@router.get("/xarita", response_class=HTMLResponse)
async def map_page(request: Request, deal: str = "sale"):
    deal = deal if deal in catalog.DEAL_LABELS else "sale"

    async def build():
        return "site/map.html", {"deal": deal}
    return await _render_cached(request, f"map:{deal}", 600, build)


_map_json: dict[str, tuple[int, bytes]] = {}


@router.get("/xarita.json")
async def map_data(deal: str = "sale", s: AsyncSession = Depends(get_session)):
    """Xarita uchun yengil ma'lumot. Koordinatalar ~100 m gacha yaxlitlanadi (aniq manzil faqat ko'rsatuvda)."""
    deal = deal if deal in catalog.DEAL_LABELS else "sale"
    ver = await catalog_version()
    cached = _map_json.get(deal)
    if not cached or cached[0] != ver:
        rows = (await s.execute(select(Property).where(
            Property.status.in_(catalog.PUBLIC_STATUSES), Property.deal == deal,
            Property.lat.is_not(None), Property.lng.is_not(None)).limit(2000))).unique().scalars().all()
        await s.close()
        items = []
        for p in rows:
            short = f"{p.price_usd // 1000}k $" if p.deal == "sale" and p.price_usd >= 10_000 else catalog.price_text(p)
            items.append({"id": p.id, "lat": round(p.lat, 3), "lng": round(p.lng, 3), "deal": p.deal,
                          "price": catalog.price_text(p), "price_short": short.replace(" / oy", "/oy"),
                          "title": catalog.headline(p), "landmark": p.landmark,
                          "img": p.cover.url("sm") if p.cover else None})
        cached = (ver, orjson.dumps(items))
        _map_json[deal] = cached
    return Response(cached[1], media_type="application/json", headers={"Cache-Control": "public, max-age=60"})


@router.get("/sotmoqchiman", response_class=HTMLResponse)
async def sell_page(request: Request):
    async def build():
        return "site/sell.html", {}
    return await _render_cached(request, "sell", 600, build)


@router.post("/lead")
async def lead_submit(
    request: Request,
    phone: str = Form(...), name: str = Form(""), note: str = Form(""),
    property_id: int | None = Form(None), kind: str = Form("buy"),
    website: str = Form(""),  # honeypot: odam ko'rmaydi, spam-bot to'ldiradi
    s: AsyncSession = Depends(get_session),
):
    ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "?")
    hits = await kv_incr(f"rl:lead:{ip}", ttl=3600)
    wants_json = "application/json" in request.headers.get("accept", "")

    def reply(ok: bool, msg: str, status: int = 200):
        if wants_json:
            return Response(content=f'{{"ok": {str(ok).lower()}, "message": "{msg}"}}',
                            media_type="application/json", status_code=status)
        return RedirectResponse(f"/rahmat?ok={int(ok)}", status_code=303)

    if website:
        return reply(True, "Rahmat!")
    if hits > 5:
        return reply(False, "Juda ko'p urinish. Birozdan so'ng qayta urinib ko'ring.", 429)
    norm = normalize_phone(phone)
    if not norm:
        return reply(False, "Telefon raqamni to'g'ri kiriting: +998 90 123 45 67", 422)
    if property_id and not await s.get(Property, property_id):
        property_id = None

    await create_lead(
        s, phone=norm, name=name.strip()[:120] or None, source="site",
        kind="sell" if kind == "sell" else "buy", property_id=property_id, note=note.strip()[:1000] or None,
    )
    return reply(True, "Rahmat! Mutaxassisimiz tez orada siz bilan bog'lanadi.")


@router.get("/rahmat", response_class=HTMLResponse)
async def thanks(request: Request, ok: int = 1):
    return templates.TemplateResponse(request, "site/thanks.html", {"ok": ok, "site": await load_all()})


@router.get("/robots.txt", response_class=PlainTextResponse)
async def robots():
    return f"User-agent: *\nDisallow: /admin\nSitemap: {get_env().base_url}/sitemap.xml\n"


@router.get("/sitemap.xml")
async def sitemap(s: AsyncSession = Depends(get_session)):
    cached = await cache_get(f"sitemap:{await catalog_version()}")
    if cached is None:
        base = get_env().base_url
        rows = (await s.execute(
            select(Property.id, Property.updated_at).where(Property.status.in_(catalog.PUBLIC_STATUSES))
        )).all()
        urls = [f"<url><loc>{base}/</loc></url>", f"<url><loc>{base}/uylar?deal=sale</loc></url>",
                f"<url><loc>{base}/uylar?deal=rent</loc></url>", f"<url><loc>{base}/xarita</loc></url>"]
        urls += [
            f"<url><loc>{base}/uy/{pid}</loc><lastmod>{(upd or datetime.now(UTC)).date()}</lastmod></url>"
            for pid, upd in rows
        ]
        cached = ('<?xml version="1.0" encoding="UTF-8"?>'
                  '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(urls) + "</urlset>")
        await cache_set(f"sitemap:{await catalog_version()}", cached, ttl=3600)
    return Response(cached, media_type="application/xml")
