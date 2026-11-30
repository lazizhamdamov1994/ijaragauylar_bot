"""Admin panel: KPI dashboard, CRM (lidlar), e'lonlar, agentlar, sozlamalar."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.cache import bump_catalog, redis
from nihol.db import get_session
from nihol.models import Agent, Lead, LeadEvent, Property, PropertyStatus
from nihol.services import catalog, settings as st
from nihol.services.auth import hash_password, verify_password
from nihol.services.leads import STAGE_LABELS, kpi, month_bounds, set_stage
from nihol.services.media import disk_usage_percent
from nihol.web.app import templates

router = APIRouter(prefix="/admin")


async def current_admin(request: Request, s: AsyncSession = Depends(get_session)) -> Agent:
    aid = request.session.get("agent_id")
    agent = await s.get(Agent, aid) if aid else None
    if not agent or not agent.is_admin or not agent.is_active:
        raise HTTPException(status_code=303, headers={"Location": "/admin/login"})
    return agent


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
    key = f"nihol:rl:login:{request.headers.get('x-real-ip') or request.client.host}"
    if int(await redis.incr(key)) > 10:
        return render(request, "login.html", error="Juda ko'p urinish. 15 daqiqadan so'ng urinib ko'ring.")
    await redis.expire(key, 900)
    agent = (await s.execute(select(Agent).where(Agent.login == login.strip()))).scalars().first()
    if not agent or not agent.is_admin or not verify_password(password, agent.password_hash):
        return render(request, "login.html", error="Login yoki parol noto'g'ri")
    await redis.delete(key)
    request.session.clear()
    request.session["agent_id"] = agent.id
    return RedirectResponse("/admin", status_code=303)


@router.post("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/admin/login", status_code=303)


# ---------- Dashboard / KPI ----------

@router.get("", response_class=HTMLResponse)
async def dashboard(request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    start, end = month_bounds()
    stages = dict((await s.execute(
        select(Lead.stage, func.count()).where(Lead.created_at >= start).group_by(Lead.stage))).all())
    overdue = (await s.execute(select(func.count(Lead.id)).where(Lead.stage == "new"))).scalar_one()
    return render(
        request, "dashboard.html", me=me, kpi=await kpi(s, start, end), month=start,
        prop_stats=await catalog.stats(s), stages=stages, new_leads=overdue, disk=disk_usage_percent(),
    )


# ---------- CRM ----------

@router.get("/leads", response_class=HTMLResponse)
async def leads(request: Request, stage: str | None = None, me: Agent = Depends(current_admin),
                s: AsyncSession = Depends(get_session)):
    stmt = select(Lead).order_by(Lead.created_at.desc()).limit(200)
    if stage in STAGE_LABELS:
        stmt = stmt.where(Lead.stage == stage)
    items = (await s.execute(stmt)).unique().scalars().all()
    agents = (await s.execute(select(Agent).where(Agent.is_active.is_(True)))).scalars().all()
    counts = dict((await s.execute(select(Lead.stage, func.count()).group_by(Lead.stage))).all())
    return render(request, "leads.html", me=me, items=items, stage=stage, agents=agents, counts=counts)


@router.post("/leads/{lead_id}", dependencies=[Depends(check_csrf)])
async def lead_update(lead_id: int, request: Request, me: Agent = Depends(current_admin),
                      s: AsyncSession = Depends(get_session)):
    form = await request.form()
    lead = await s.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    if form.get("agent_id") is not None:
        new_agent = int(form["agent_id"]) if form["agent_id"] else None
        if new_agent != lead.agent_id:
            lead.agent_id = new_agent
            s.add(LeadEvent(lead_id=lead.id, agent_id=me.id, type="assign", text=f"agent={new_agent}"))
    if form.get("note"):
        s.add(LeadEvent(lead_id=lead.id, agent_id=me.id, type="note", text=str(form["note"])[:1000]))
    await s.commit()
    amount = str(form.get("deal_amount") or "").replace(" ", "")
    await set_stage(s, lead, str(form.get("stage") or lead.stage), me.id,
                    int(amount) if amount.isdigit() else None)
    return RedirectResponse(request.headers.get("referer") or "/admin/leads", status_code=303)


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
    now = datetime.now(timezone.utc)
    if status == PropertyStatus.published.value and not p.published_at:
        p.published_at = now
    if status == PropertyStatus.sold.value:
        p.sold_at = now
    p.status = status
    await s.commit()
    await bump_catalog()
    return RedirectResponse(request.headers.get("referer") or "/admin/properties", status_code=303)


# ---------- Agentlar ----------

@router.get("/agents", response_class=HTMLResponse)
async def agents(request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    items = (await s.execute(select(Agent).order_by(Agent.is_active.desc(), Agent.full_name))).scalars().all()
    return render(request, "agents.html", me=me, items=items)


@router.post("/agents", dependencies=[Depends(check_csrf)])
async def agent_save(request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    f = await request.form()
    agent = await s.get(Agent, int(f["id"])) if f.get("id") else Agent()

    def num(k: str, cast=int):
        v = str(f.get(k) or "0").replace(",", ".").strip()
        return cast(v) if v else 0

    agent.full_name = str(f.get("full_name") or "").strip()[:120] or "Agent"
    agent.phone = str(f.get("phone") or "").strip() or None
    agent.tg_id = int(f["tg_id"]) if str(f.get("tg_id") or "").isdigit() else None
    agent.is_active = f.get("is_active") == "on"
    agent.target_leads, agent.target_viewings, agent.target_deals = num("target_leads"), num("target_viewings"), num("target_deals")
    agent.commission_percent = num("commission_percent", float)
    if agent.id != me.id:  # o'zini admin huquqidan mahrum qilib qo'ymasin
        agent.is_admin = f.get("is_admin") == "on"
    if f.get("login"):
        agent.login = str(f["login"]).strip()
    if f.get("password"):
        agent.password_hash = hash_password(str(f["password"]))
    s.add(agent)
    await s.commit()
    return RedirectResponse("/admin/agents", status_code=303)


# ---------- Sozlamalar ----------

@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, saved: str | None = None, me: Agent = Depends(current_admin)):
    values = await st.load_all(force=True)
    return render(request, "settings.html", me=me, defs=st.DEFS, groups=st.GROUPS, values=values,
                  mask=st.mask, saved=saved, error=None)


@router.post("/settings", dependencies=[Depends(check_csrf)])
async def settings_save(request: Request, me: Agent = Depends(current_admin)):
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
                      mask=st.mask, saved=None, error=f"Qiymat noto'g'ri: {e}")
    await bump_catalog()  # sayt nomi/telefon kabi o'zgarishlar sahifalarda darhol ko'rinsin
    return RedirectResponse(f"/admin/settings?saved={','.join(restarted) or '1'}", status_code=303)
