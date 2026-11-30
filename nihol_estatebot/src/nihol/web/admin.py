"""Admin panel: kirish, e'lonlar, xodimlar, sozlamalar. CRM (dashboard, lidlar, topshiriqlar, tahlil) — admin_crm.py."""
from __future__ import annotations

import asyncio
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.cache import Q_CHANNEL, Q_WEBHOOK, bump_catalog, cache_get, cache_set, enqueue, kv_delete, kv_incr
from nihol.config import get_env
from nihol.db import get_session
from nihol.models import Agent, ApiKey, Property, PropertyStatus, Webhook
from nihol.services import catalog, integrations, system
from nihol.services import settings as st
from nihol.services.auth import hash_password, verify_password
from nihol.services.connections import check_connections
from nihol.services.roles import ROLE_HELP, ROLE_LABELS
from nihol.web.app import templates

router = APIRouter(prefix="/admin")


async def current_admin(request: Request, s: AsyncSession = Depends(get_session)) -> Agent:
    """Admin panelga kirgan xodim (rahbar, admin yoki moderator)."""
    aid = request.session.get("agent_id")
    agent = await s.get(Agent, aid) if aid else None
    if not agent or not agent.can_panel or not agent.is_active:
        raise HTTPException(status_code=303, headers={"Location": "/admin/login"})
    return agent


async def current_manager(me: Agent = Depends(current_admin)) -> Agent:
    """Sozlamalar, xodimlar, API — faqat rahbar va admin."""
    if not me.can_manage:
        raise HTTPException(403, "Bu bo'lim faqat rahbar va admin uchun")
    return me


async def check_csrf(request: Request) -> None:
    form = await request.form()
    if not form.get("csrf") or form.get("csrf") != request.session.get("csrf"):
        raise HTTPException(400, "CSRF token xato. Sahifani yangilang.")


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, f"admin/{name}", ctx)


# ---------- Kirish ----------

@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return render(request, "login.html", error=None)


@router.post("/login")
async def login(request: Request, login: str = Form(...), password: str = Form(...),
                s: AsyncSession = Depends(get_session)):
    key = f"rl:login:{request.headers.get('x-real-ip') or request.client.host}"
    if await kv_incr(key, ttl=900) > 10:
        return render(request, "login.html", error="Juda ko'p urinish. 15 daqiqadan so'ng urinib ko'ring.")
    agent = (await s.execute(select(Agent).where(Agent.login == login.strip()))).scalars().first()
    if not agent or not agent.can_panel or not agent.is_active or not verify_password(password, agent.password_hash):
        return render(request, "login.html", error="Login yoki parol noto'g'ri")
    await kv_delete(key)
    request.session.clear()
    request.session["agent_id"] = agent.id
    return RedirectResponse("/admin", status_code=303)


@router.post("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/admin/login", status_code=303)


# ---------- E'lonlar ----------

@router.get("/properties", response_class=HTMLResponse)
async def properties(request: Request, status: str | None = None, me: Agent = Depends(current_admin),
                     s: AsyncSession = Depends(get_session)):
    stmt = select(Property).order_by(Property.updated_at.desc()).limit(300)
    if status in catalog.STATUS_LABELS:
        stmt = stmt.where(Property.status == status)
    items = (await s.execute(stmt)).unique().scalars().all()
    return render(request, "properties.html", me=me, items=items, status=status,
                  counts=await catalog.stats(s))


@router.post("/properties/{prop_id}/status", dependencies=[Depends(check_csrf)])
async def property_status(prop_id: int, request: Request, me: Agent = Depends(current_admin),
                          s: AsyncSession = Depends(get_session)):
    status = str((await request.form()).get("status"))
    p = await s.get(Property, prop_id)
    if not p or status not in catalog.STATUS_LABELS:
        raise HTTPException(404)
    now = datetime.now(UTC)
    if status == PropertyStatus.published.value and not p.published_at:
        p.published_at = now
    if status == PropertyStatus.sold.value:
        p.sold_at = now
    old, p.status = p.status, status
    await s.commit()
    await bump_catalog()
    await integrations.property_event(p, old)
    if status == "sold":
        await enqueue(Q_CHANNEL, {"property_id": p.id, "action": "sold"})
    return RedirectResponse(request.headers.get("referer") or "/admin/properties", status_code=303)


# ---------- Xodimlar ----------

@router.get("/agents", response_class=HTMLResponse)
async def agents(request: Request, me: Agent = Depends(current_manager), s: AsyncSession = Depends(get_session)):
    items = (await s.execute(select(Agent).order_by(Agent.is_active.desc(), Agent.role, Agent.full_name))).scalars().all()
    return render(request, "agents.html", me=me, items=items, ROLE_LABELS=ROLE_LABELS, ROLE_HELP=ROLE_HELP,
                  bot_username=await st.cfg("bot_username"))


@router.post("/agents", dependencies=[Depends(check_csrf)])
async def agent_save(request: Request, me: Agent = Depends(current_manager), s: AsyncSession = Depends(get_session)):
    f = await request.form()
    agent = await s.get(Agent, int(f["id"])) if f.get("id") else Agent()

    def num(k: str, cast=int):
        v = str(f.get(k) or "0").replace(",", ".").strip()
        return cast(v) if v else 0

    agent.full_name = str(f.get("full_name") or "").strip()[:120] or "Xodim"
    agent.phone = str(f.get("phone") or "").strip() or None
    tg = str(f.get("tg_id") or "").strip()
    agent.tg_id = int(tg) if tg.lstrip("-").isdigit() else None
    agent.is_active = f.get("is_active") == "on"
    agent.target_leads, agent.target_viewings, agent.target_deals = num("target_leads"), num("target_viewings"), num("target_deals")
    agent.target_listings = num("target_listings")
    agent.commission_percent = num("commission_percent", float)
    role = str(f.get("role") or "agent")
    if role == "director" and not me.is_director and agent.role != "director":
        role = agent.role or "agent"  # rahbarni faqat rahbar tayinlaydi
    if agent.id != me.id:  # o'zini huquqdan mahrum qilib qo'ymasin
        agent.set_role(role)
    elif not agent.role:
        agent.set_role(role)
    if f.get("login"):
        agent.login = str(f["login"]).strip()
    if f.get("password"):
        agent.password_hash = hash_password(str(f["password"]))
    if not agent.id or not agent.tg_id and not agent.invite_code:
        agent.invite_code = agent.invite_code or secrets.token_urlsafe(9)
    s.add(agent)
    try:
        await s.commit()
    except IntegrityError:
        await s.rollback()
        raise HTTPException(400, "Bu Telegram ID yoki login boshqa xodimda band") from None
    return RedirectResponse(f"/admin/agents#a{agent.id}", status_code=303)


@router.post("/agents/{agent_id}/invite", dependencies=[Depends(check_csrf)])
async def agent_invite(agent_id: int, me: Agent = Depends(current_manager), s: AsyncSession = Depends(get_session)):
    """Yangi taklif havolasi (eski havola bekor bo'ladi). Telegram ID qayta biriktiriladi."""
    agent = await s.get(Agent, agent_id)
    if not agent:
        raise HTTPException(404)
    agent.invite_code = secrets.token_urlsafe(9)
    await s.commit()
    return RedirectResponse(f"/admin/agents#a{agent.id}", status_code=303)


# ---------- Sozlamalar ----------

@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, saved: str | None = None, me: Agent = Depends(current_manager)):
    values = await st.load_all(force=True)
    return render(request, "settings.html", me=me, defs=st.DEFS, groups=st.GROUPS, values=values,
                  mask=st.mask, saved=saved, error=None, report=None)


@router.post("/settings/check", dependencies=[Depends(check_csrf)])
async def settings_check(request: Request, me: Agent = Depends(current_manager)):
    """Bot token, kanal va guruhlarni Telegram orqali tekshiradi (xabar yubormaydi)."""
    report = await check_connections()
    values = await st.load_all(force=True)
    return render(request, "settings.html", me=me, defs=st.DEFS, groups=st.GROUPS, values=values,
                  mask=st.mask, saved=None, error=None, report=report)


@router.post("/settings", dependencies=[Depends(check_csrf)])
async def settings_save(request: Request, me: Agent = Depends(current_manager)):
    form = await request.form()
    changes = {}
    for d in st.DEFS:
        if d.type == "bool":
            changes[d.key] = "on" if form.get(d.key) == "on" else ""
        elif d.key in form:
            changes[d.key] = form[d.key]
    try:
        restarted = await st.save(changes)
    except (ValueError, KeyError) as e:
        values = await st.load_all(force=True)
        return render(request, "settings.html", me=me, defs=st.DEFS, groups=st.GROUPS, values=values,
                      mask=st.mask, saved=None, error=f"Qiymat noto'g'ri: {e}", report=None)
    await bump_catalog()  # sayt nomi/telefon kabi o'zgarishlar sahifalarda darhol ko'rinsin
    return RedirectResponse(f"/admin/settings?saved={','.join(restarted) or '1'}", status_code=303)


# ---------- Tizim holati ----------

@router.get("/system", response_class=HTMLResponse)
async def system_page(request: Request, done: str | None = None, me: Agent = Depends(current_manager)):
    snap = await system.snapshot(with_media=False)
    media = await cache_get("system:media")
    if media is None:  # ko'p faylni sanash sekin — 10 daqiqada bir marta
        size, files = await asyncio.to_thread(system.dir_size, get_env().media_root)
        media = {"size": size, "files": files}
        await cache_set("system:media", media, ttl=600)
    snap["media_size"], snap["media_files"] = media["size"], media["files"]
    st_values = await st.load_all()
    return render(request, "system.html", me=me, s=snap, human=system.human, done=done,
                  thresholds={"ram": st_values["ram_alert_percent"], "disk": st_values["disk_alert_percent"]})


@router.post("/system/backup", dependencies=[Depends(check_csrf)])
async def system_backup(me: Agent = Depends(current_manager)):
    try:
        target = await asyncio.to_thread(system.make_backup)
    except RuntimeError as e:
        raise HTTPException(400, str(e)) from None
    return RedirectResponse(f"/admin/system?done={target.name}", status_code=303)


# ---------- API va integratsiya ----------

async def _api_page(request: Request, me: Agent, s: AsyncSession, new_key: str | None = None) -> HTMLResponse:
    keys = (await s.execute(select(ApiKey).order_by(ApiKey.is_active.desc(), ApiKey.created_at.desc()))).scalars().all()
    hooks = (await s.execute(select(Webhook).order_by(Webhook.created_at.desc()))).scalars().all()
    return render(request, "api.html", me=me, keys=keys, hooks=hooks, new_key=new_key,
                  SCOPES=integrations.SCOPES, EVENTS=integrations.EVENTS, base_url=get_env().base_url)


@router.get("/api", response_class=HTMLResponse)
async def api_page(request: Request, me: Agent = Depends(current_manager), s: AsyncSession = Depends(get_session)):
    return await _api_page(request, me, s)


@router.post("/api/keys", dependencies=[Depends(check_csrf)])
async def api_key_create(request: Request, me: Agent = Depends(current_manager), s: AsyncSession = Depends(get_session)):
    form = await request.form()
    scopes = [x for x in form.getlist("scopes") if x in integrations.SCOPES] or ["properties:read"]
    raw, prefix = integrations.new_key()
    s.add(ApiKey(name=str(form.get("name") or "Integratsiya")[:80], prefix=prefix,
                 key_hash=integrations.hash_key(raw), scopes=scopes, created_by_id=me.id))
    await s.commit()
    # Kalit faqat shu javobda bir marta ko'rsatiladi (cookie/sessiyaga yozilmaydi, bazada faqat xeshi)
    return await _api_page(request, me, s, new_key=raw)


@router.post("/api/keys/{key_id}/revoke", dependencies=[Depends(check_csrf)])
async def api_key_revoke(key_id: int, me: Agent = Depends(current_manager), s: AsyncSession = Depends(get_session)):
    key = await s.get(ApiKey, key_id)
    if key:
        key.is_active = False
        await s.commit()
    return RedirectResponse("/admin/api", status_code=303)


@router.post("/api/hooks", dependencies=[Depends(check_csrf)])
async def webhook_create(request: Request, me: Agent = Depends(current_manager), s: AsyncSession = Depends(get_session)):
    form = await request.form()
    url = str(form.get("url") or "").strip()
    if not url.startswith(("https://", "http://")):
        raise HTTPException(400, "URL https:// bilan boshlanishi kerak")
    events = [x for x in form.getlist("events") if x in integrations.EVENTS] or list(integrations.EVENTS)
    s.add(Webhook(url=url[:500], secret=secrets.token_hex(24), events=events))
    await s.commit()
    integrations.forget_hooks_cache()
    return RedirectResponse("/admin/api", status_code=303)


@router.post("/api/hooks/{hook_id}", dependencies=[Depends(check_csrf)])
async def webhook_action(hook_id: int, request: Request, me: Agent = Depends(current_manager),
                         s: AsyncSession = Depends(get_session)):
    hook = await s.get(Webhook, hook_id)
    if not hook:
        raise HTTPException(404)
    action = (await request.form()).get("action")
    if action == "delete":
        await s.delete(hook)
    elif action == "toggle":
        hook.is_active = not hook.is_active
    elif action == "test":
        await enqueue(Q_WEBHOOK, {"webhook_id": hook.id, "event": "ping", "data": {"message": "Nihol Estate test"},
                                  "ts": datetime.now(UTC).isoformat()})
    await s.commit()
    integrations.forget_hooks_cache()
    return RedirectResponse("/admin/api", status_code=303)
