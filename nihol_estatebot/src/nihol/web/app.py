"""FastAPI ilova: ommaviy sayt + admin panel + healthcheck.

Yuklamaga chidamlilik:
  * Caddy statik va media fayllarni o'zi beradi (Python'ga yetib kelmaydi);
  * tayyor HTML har bir jarayon xotirasida keshlanadi (e'lon o'zgarsa kesh avtomatik yangilanadi);
  * ko'rishlar soni xotirada yig'iladi va bazaga har 30 soniyada bitta tranzaksiyada yoziladi.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from nihol import __version__
from nihol.cache import heartbeat, ping
from nihol.config import get_env
from nihol.db import engine
from nihol.services import catalog
from nihol.services.leads import SOURCE_LABELS, STAGE_LABELS

BASE = Path(__file__).parent
templates = Jinja2Templates(directory=BASE / "templates")
templates.env.globals.update(
    money=catalog.money, headline=catalog.headline, slugify=catalog.slugify, specs=catalog.specs,
    price_text=catalog.price_text, status_label=catalog.status_label, DEAL_LABELS=catalog.DEAL_LABELS,
    TYPE_LABELS=catalog.TYPE_LABELS, STATUS_LABELS=catalog.STATUS_LABELS,
    STAGE_LABELS=STAGE_LABELS, SOURCE_LABELS=SOURCE_LABELS, version=__version__,
)


def csrf_token(request: Request) -> str:
    tok = request.session.get("csrf")
    if not tok:
        tok = request.session["csrf"] = secrets.token_urlsafe(24)
    return tok


templates.env.globals["csrf_token"] = csrf_token


def local_time(dt, fmt: str = "%d.%m %H:%M") -> str:
    from zoneinfo import ZoneInfo
    return dt.astimezone(ZoneInfo(get_env().timezone)).strftime(fmt) if dt else "—"


templates.env.filters["local"] = local_time


async def _background() -> None:
    """Ko'rishlarni bazaga yozish va "tirikman" belgisi (har 30 s)."""
    from nihol.web.site import flush_views
    while True:
        await asyncio.sleep(30)
        try:
            await flush_views()
            await heartbeat("web")
        except Exception:
            logging.getLogger("nihol.web").exception("fon vazifasi xatosi")


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_background())
    yield
    task.cancel()
    from nihol.web.site import flush_views
    await flush_views()  # to'xtashda yig'ilgan ko'rishlar yo'qolmasin
    await engine.dispose()


def create_app() -> FastAPI:
    env = get_env()
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        SessionMiddleware, secret_key=env.secret_key, session_cookie="nihol_admin",
        max_age=60 * 60 * 12, same_site="lax", https_only=env.base_url.startswith("https"),
        path="/admin",
    )
    app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
    # Serverda /media ni Caddy o'zi beradi (so'rov bu yerga yetib kelmaydi); noutbukda esa ilova beradi
    env.media_root.mkdir(parents=True, exist_ok=True)
    app.mount("/media", StaticFiles(directory=env.media_root), name="media")

    from nihol.web import admin, admin_crm, site
    from nihol.web.api import api
    app.mount("/api", api)  # REST API — o'z hujjati bilan: /api/docs
    app.include_router(site.router)
    app.include_router(admin_crm.router)
    app.include_router(admin.router)

    @app.get("/health")
    async def health():
        await ping()
        return JSONResponse({"ok": True, "version": __version__})

    return app


app = create_app()
