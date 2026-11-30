"""Ommaviy sayt: bosh sahifa, katalog, e'lon sahifasi, lid formasi, SEO."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from math import ceil

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.cache import cache_get, cache_set, catalog_version, redis
from nihol.config import get_env
from nihol.db import get_session
from nihol.models import Property
from nihol.services import catalog
from nihol.services.leads import create_lead, normalize_phone
from nihol.services.settings import load_all
from nihol.web.app import templates

router = APIRouter()
PER_PAGE = 12
VIEWS_KEY = "nihol:views"  # hash: prop_id -> ko'rishlar (worker bazaga yozadi)
NOT_FOUND = b"__404__"


async def _render_cached(request: Request, key: str, ttl: int, builder, session: AsyncSession | None = None) -> HTMLResponse:
    """Tayyor HTMLni Redis'da keshlaydi (kalitda katalog versiyasi bor: e'lon o'zgarsa kesh yangilanadi).

    Kesh eskirgan paytda 1000 ta so'rov bir vaqtda bazaga yopirilmasligi uchun "single-flight":
    sahifani faqat bitta jarayon quradi (Redis lock), qolganlari tayyor bo'lishini kutadi.
    """
    full_key = f"nihol:html:{await catalog_version()}:{key}"
    html = await redis.get(full_key)
    if html is None:
        lock = f"{full_key}:lock"
        if not await redis.set(lock, 1, nx=True, ex=10):
            for _ in range(60):  # 3 soniyagacha boshqa jarayon qurib bo'lishini kutamiz
                await asyncio.sleep(0.05)
                html = await redis.get(full_key)
                if html is not None:
                    break
        if html is None:
            try:
                template, ctx = await builder()
            except HTTPException as e:
                if e.status_code == 404:
                    await redis.set(full_key, NOT_FOUND, ex=60)  # mavjud bo'lmagan sahifani ham keshlaymiz
                raise
            finally:
                if session is not None:
                    await session.close()  # ulanishni darhol pool'ga qaytaramiz (render paytida band qilmaydi)
                await redis.delete(lock)
            ctx.update(request=request, site=await load_all(), base_url=get_env().base_url)
            html = templates.get_template(template).render(ctx).encode()
            await redis.set(full_key, html, ex=ttl)
    if html == NOT_FOUND:
        raise HTTPException(404)
    return HTMLResponse(html, headers={"Cache-Control": "public, max-age=30"})


@router.get("/", response_class=HTMLResponse)
async def home(request: Request, s: AsyncSession = Depends(get_session)):
    async def build():
        latest, total = await catalog.search(s, catalog.Filters(), per_page=8)
        return "site/home.html", {"latest": latest, "total": total}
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
    await redis.hincrby(VIEWS_KEY, str(prop_id), 1)

    async def build():
        p = await catalog.get_public(s, prop_id)
        if not p:
            raise HTTPException(404)
        similar, _ = await catalog.search(
            s, catalog.Filters(type=p.prop_type, district=p.district), per_page=5)
        similar = [x for x in similar if x.id != p.id][:4]
        return "site/detail.html", {"p": p, "similar": similar}
    return await _render_cached(request, f"uy:{prop_id}", 300, build, s)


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
    rl_key = f"nihol:rl:lead:{ip}"
    hits = await redis.incr(rl_key)
    if hits == 1:
        await redis.expire(rl_key, 3600)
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
        urls = [f"<url><loc>{base}/</loc></url>", f"<url><loc>{base}/uylar</loc></url>"]
        urls += [
            f"<url><loc>{base}/uy/{pid}</loc><lastmod>{(upd or datetime.now(timezone.utc)).date()}</lastmod></url>"
            for pid, upd in rows
        ]
        cached = ('<?xml version="1.0" encoding="UTF-8"?>'
                  '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(urls) + "</urlset>")
        await cache_set(f"sitemap:{await catalog_version()}", cached, ttl=3600)
    return Response(cached, media_type="application/xml")
