"""FastAPI ilova: ommaviy sayt + admin panel + healthcheck.

Yuklamaga chidamlilik:
  * nginx statik va media fayllarni o'zi beradi, sahifalarni 10 soniya micro-cache qiladi;
  * ilova ichida tayyor HTML Redis'da keshlanadi (e'lon o'zgarsa kesh avtomatik yangilanadi);
  * ko'rishlar soni Redis'da yig'iladi, bazaga worker har daqiqada bir marta yozadi.
"""
from __future__ import annotations

import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from nihol import __version__
from nihol.cache import redis
from nihol.config import get_env
from nihol.db import engine
from nihol.services import catalog
from nihol.services.leads import SOURCE_LABELS, STAGE_LABELS

BASE = Path(__file__).parent
templates = Jinja2Templates(directory=BASE / "templates")
templates.env.globals.update(
    money=catalog.money, headline=catalog.headline, slugify=catalog.slugify, specs=catalog.specs,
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await engine.dispose()
    await redis.aclose()


def create_app() -> FastAPI:
    env = get_env()
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        SessionMiddleware, secret_key=env.secret_key, session_cookie="nihol_admin",
        max_age=60 * 60 * 12, same_site="lax", https_only=env.base_url.startswith("https"),
        path="/admin",
    )
    app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
    if env.debug:  # prod'da /media ni nginx beradi
        env.media_root.mkdir(parents=True, exist_ok=True)
        app.mount("/media", StaticFiles(directory=env.media_root), name="media")

    from nihol.web import admin, site
    app.include_router(site.router)
    app.include_router(admin.router)

    @app.get("/health")
    async def health():
        async with engine.connect() as c:
            await c.execute(text("select 1"))
        await redis.ping()
        return JSONResponse({"ok": True, "version": __version__})

    return app


app = create_app()
