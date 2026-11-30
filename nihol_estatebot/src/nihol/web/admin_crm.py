"""Admin panel — CRM: dashboard, lidlar va lid kartochkasi, ko'rsatuvlar, topshiriqlar, tahlil."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.cache import notify, queue_sizes
from nihol.config import get_env
from nihol.db import get_session
from nihol.models import Agent, Lead, LeadEvent, Property, Task, Viewing
from nihol.services import catalog, kpi
from nihol.services.leads import (
    EVENT_LABELS,
    SOURCE_LABELS,
    STAGE_LABELS,
    add_event,
    lead_score,
    month_bounds,
    set_next_action,
    set_stage,
)
from nihol.services.media import disk_usage_percent
from nihol.services.settings import load_all
from nihol.services.tasks import PRIORITY_LABELS, create_task, set_task_status
from nihol.services.tasks import STATUS_LABELS as TASK_STATUS
from nihol.web.admin import check_csrf, current_admin, render

router = APIRouter(prefix="/admin")
TZ = ZoneInfo(get_env().timezone)


def parse_local(value: str | None) -> datetime | None:
    """<input type=datetime-local> qiymati (Toshkent vaqti) -> UTC."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).replace(tzinfo=TZ).astimezone(UTC)
    except ValueError:
        return None


def periods() -> dict[str, tuple[datetime, datetime, str]]:
    start, end = month_bounds()
    prev_end = start
    prev_start = month_bounds(start - timedelta(days=1))[0]
    now = datetime.now(TZ)
    return {
        "month": (start, end, "Shu oy"),
        "prev": (prev_start, prev_end, "O'tgan oy"),
        "90d": (now - timedelta(days=90), now + timedelta(minutes=1), "So'nggi 90 kun"),
        "year": (now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0), now + timedelta(minutes=1), "Shu yil"),
    }


async def active_agents(s: AsyncSession) -> list[Agent]:
    return list((await s.execute(select(Agent).where(Agent.is_active.is_(True)).order_by(Agent.full_name))).scalars())


def back(request: Request, default: str) -> RedirectResponse:
    return RedirectResponse(request.headers.get("referer") or default, status_code=303)


# ---------- Dashboard ----------

@router.get("", response_class=HTMLResponse)
async def dashboard(request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    start, end = month_bounds()
    now = datetime.now(UTC)
    day_start = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    new_leads = (await s.execute(select(func.count(Lead.id)).where(Lead.stage == "new"))).scalar_one()
    overdue_tasks = (await s.execute(select(func.count(Task.id)).where(
        Task.status.in_(("open", "in_progress")), Task.due_at < now))).scalar_one()
    today_views = (await s.execute(select(Viewing).where(
        Viewing.scheduled_at >= day_start, Viewing.scheduled_at < day_start + timedelta(days=1),
        Viewing.status == "planned").order_by(Viewing.scheduled_at))).unique().scalars().all()
    my_tasks = (await s.execute(select(Task).where(
        Task.assignee_id == me.id, Task.status.in_(("open", "in_progress")))
        .order_by(Task.due_at.asc().nulls_last()).limit(8))).unique().scalars().all()
    return render(
        request, "dashboard.html", me=me, month=start, now=now,
        kpi=await kpi.agent_kpis(s, start, end), funnel=await kpi.funnel(s, start, end),
        pipeline=await kpi.pipeline(s, start, end), prop_stats=await catalog.stats(s),
        new_leads=new_leads, overdue_tasks=overdue_tasks, today_views=today_views, my_tasks=my_tasks,
        disk=disk_usage_percent(), queues=await queue_sizes(), PRIORITY_LABELS=PRIORITY_LABELS,
    )


# ---------- Lidlar ----------

@router.get("/leads", response_class=HTMLResponse)
async def leads(request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    q = request.query_params
    stage, agent_id, source, flt, text = q.get("stage"), q.get("agent"), q.get("source"), q.get("f"), (q.get("q") or "").strip()
    now = datetime.now(UTC)
    stmt = select(Lead).order_by(Lead.created_at.desc()).limit(300)
    if stage in STAGE_LABELS:
        stmt = stmt.where(Lead.stage == stage)
    if agent_id and agent_id.isdigit():
        stmt = stmt.where(Lead.agent_id == int(agent_id))
    if source in SOURCE_LABELS:
        stmt = stmt.where(Lead.source == source)
    if flt == "overdue":
        stmt = stmt.where(Lead.next_action_at < now, Lead.stage.not_in(("won", "lost")))
    elif flt == "no_next":
        stmt = stmt.where(Lead.next_action_at.is_(None), Lead.stage.not_in(("new", "won", "lost")))
    if text:
        like = f"%{text}%"
        stmt = stmt.where(or_(Lead.phone.like(like), Lead.name.like(like), Lead.note.like(like)))
    items = (await s.execute(stmt)).unique().scalars().all()
    counts = dict((await s.execute(select(Lead.stage, func.count()).group_by(Lead.stage))).all())
    scored = [(lead, *lead_score(lead, now)) for lead in items]
    if q.get("sort") == "score":
        scored.sort(key=lambda x: -x[1])
    return render(request, "leads.html", me=me, items=scored, stage=stage, agents=await active_agents(s),
                  counts=counts, now=now, q=q)


@router.get("/leads/{lead_id}", response_class=HTMLResponse)
async def lead_card(lead_id: int, request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    lead = await s.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    events = (await s.execute(select(LeadEvent, Agent.full_name).outerjoin(Agent, Agent.id == LeadEvent.agent_id)
                              .where(LeadEvent.lead_id == lead.id).order_by(LeadEvent.created_at.desc()))).all()
    viewings = (await s.execute(select(Viewing).where(Viewing.lead_id == lead.id)
                                .order_by(Viewing.scheduled_at.desc()))).unique().scalars().all()
    tasks = (await s.execute(select(Task).where(Task.lead_id == lead.id).order_by(Task.created_at.desc()))).unique().scalars().all()
    # Mijozga mos boshqa e'lonlar (byudjet va qiziqqan obyekt turiga qarab) — qo'shimcha taklif uchun
    match_stmt = select(Property).where(Property.status == "published").order_by(Property.published_at.desc()).limit(6)
    if lead.property:
        match_stmt = match_stmt.where(Property.deal == lead.property.deal, Property.prop_type == lead.property.prop_type,
                                      Property.id != lead.property.id)
    if lead.budget_usd:
        match_stmt = match_stmt.where(Property.price_usd <= lead.budget_usd * 1.1)
    matches = (await s.execute(match_stmt)).unique().scalars().all()
    score, label = lead_score(lead)
    return render(request, "lead.html", me=me, lead=lead, events=events, viewings=viewings, tasks=tasks,
                  matches=matches, score=score, score_label=label, agents=await active_agents(s),
                  EVENT_LABELS=EVENT_LABELS, lost_reasons=(await load_all())["lost_reasons"],
                  PRIORITY_LABELS=PRIORITY_LABELS, TASK_STATUS=TASK_STATUS, now=datetime.now(UTC),
                  benchmark=await kpi.m2_benchmark(s, lead.property) if lead.property else None)


@router.post("/leads/{lead_id}", dependencies=[Depends(check_csrf)])
async def lead_update(lead_id: int, request: Request, me: Agent = Depends(current_admin),
                      s: AsyncSession = Depends(get_session)):
    form = await request.form()
    lead = await s.get(Lead, lead_id)
    if not lead:
        raise HTTPException(404)
    if form.get("agent_id") is not None:
        new_agent = int(form["agent_id"]) if str(form["agent_id"]).isdigit() else None
        if new_agent != lead.agent_id:
            lead.agent_id = new_agent
            agent = await s.get(Agent, new_agent) if new_agent else None
            s.add(LeadEvent(lead_id=lead.id, agent_id=me.id, type="assign", text=agent.full_name if agent else "—"))
            if agent and agent.tg_id:
                await notify(f"👔 Sizga lid biriktirildi: #{lead.id} · {lead.phone}", chat_id=agent.tg_id,
                             lead_id=lead.id, buttons="lead")
    budget = str(form.get("budget") or "").replace(" ", "")
    if budget.isdigit():
        lead.budget_usd = int(budget)
    if form.get("note"):
        s.add(LeadEvent(lead_id=lead.id, agent_id=me.id, type="note", text=str(form["note"])[:1000]))
    await s.commit()
    amount = str(form.get("deal_amount") or "").replace(" ", "")
    await set_stage(s, lead, str(form.get("stage") or lead.stage), me.id,
                    int(amount) if amount.isdigit() else None, str(form.get("lost_reason") or "") or None)
    return back(request, f"/admin/leads/{lead.id}")


@router.post("/leads/{lead_id}/event", dependencies=[Depends(check_csrf)])
async def lead_event(lead_id: int, request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    form = await request.form()
    lead = await s.get(Lead, lead_id)
    text = str(form.get("text") or "").strip()
    if not lead or not text:
        raise HTTPException(400, "Matn bo'sh")
    await add_event(s, lead, "call" if form.get("type") == "call" else "note", text, me.id)
    return back(request, f"/admin/leads/{lead_id}")


@router.post("/leads/{lead_id}/next", dependencies=[Depends(check_csrf)])
async def lead_next(lead_id: int, request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    form = await request.form()
    lead = await s.get(Lead, lead_id)
    at = parse_local(str(form.get("at") or ""))
    if not lead or not at:
        raise HTTPException(400, "Sana va vaqtni kiriting")
    await set_next_action(s, lead, str(form.get("text") or "Qo'ng'iroq qilish"), at, me.id)
    return back(request, f"/admin/leads/{lead_id}")


@router.post("/leads/{lead_id}/viewing", dependencies=[Depends(check_csrf)])
async def lead_viewing(lead_id: int, request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    form = await request.form()
    lead = await s.get(Lead, lead_id)
    at = parse_local(str(form.get("at") or ""))
    pid = str(form.get("property_id") or "")
    if not lead or not at or not pid.isdigit() or not await s.get(Property, int(pid)):
        raise HTTPException(400, "E'lon raqami va vaqtni to'g'ri kiriting")
    s.add(Viewing(lead_id=lead.id, property_id=int(pid), agent_id=lead.agent_id, scheduled_at=at))
    s.add(LeadEvent(lead_id=lead.id, agent_id=me.id, type="viewing", text=f"#{pid}, {at.astimezone(TZ):%d.%m %H:%M}"))
    await s.commit()
    if lead.stage in ("new", "contacted"):
        await set_stage(s, lead, "viewing", me.id)
    if lead.agent and lead.agent.tg_id:
        await notify(f"📅 Ko'rsatuv belgilandi: e'lon #{pid}, {at.astimezone(TZ):%d.%m %H:%M}\n📞 {lead.phone}",
                     chat_id=lead.agent.tg_id)
    return back(request, f"/admin/leads/{lead_id}")


@router.post("/viewings/{viewing_id}", dependencies=[Depends(check_csrf)])
async def viewing_update(viewing_id: int, request: Request, me: Agent = Depends(current_admin),
                         s: AsyncSession = Depends(get_session)):
    form = await request.form()
    v = await s.get(Viewing, viewing_id)
    if not v:
        raise HTTPException(404)
    if form.get("status") in ("planned", "done", "cancelled", "no_show"):
        v.status = str(form["status"])
    if form.get("feedback"):
        v.feedback = str(form["feedback"])[:2000]
    await s.commit()
    return back(request, f"/admin/leads/{v.lead_id}")


# ---------- Topshiriqlar ----------

@router.get("/tasks", response_class=HTMLResponse)
async def tasks_page(request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    q = request.query_params
    now = datetime.now(UTC)
    stmt = select(Task).order_by(Task.status.in_(("done", "cancelled")), Task.due_at.asc().nulls_last()).limit(300)
    view = q.get("v", "open")
    if view == "open":
        stmt = stmt.where(Task.status.in_(("open", "in_progress")))
    elif view == "overdue":
        stmt = stmt.where(Task.status.in_(("open", "in_progress")), Task.due_at < now)
    elif view == "done":
        stmt = stmt.where(Task.status == "done")
    if q.get("assignee", "").isdigit():
        stmt = stmt.where(Task.assignee_id == int(q["assignee"]))
    if q.get("mine"):
        stmt = stmt.where(Task.assignee_id == me.id)
    items = (await s.execute(stmt)).unique().scalars().all()
    return render(request, "tasks.html", me=me, items=items, agents=await active_agents(s), view=view, q=q, now=now,
                  PRIORITY_LABELS=PRIORITY_LABELS, TASK_STATUS=TASK_STATUS)


@router.post("/tasks", dependencies=[Depends(check_csrf)])
async def task_create(request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    form = await request.form()
    title = str(form.get("title") or "").strip()
    if not title:
        raise HTTPException(400, "Topshiriq nomini yozing")
    assignee_id = str(form.get("assignee_id") or "")
    assignee = await s.get(Agent, int(assignee_id)) if assignee_id.isdigit() else me
    lead_id = str(form.get("lead_id") or "")
    prop_id = str(form.get("property_id") or "")
    await create_task(s, title=title, assignee=assignee, created_by=me, due_at=parse_local(str(form.get("due_at") or "")),
                      priority=str(form.get("priority") or "normal"), description=str(form.get("description") or ""),
                      lead_id=int(lead_id) if lead_id.isdigit() else None,
                      property_id=int(prop_id) if prop_id.isdigit() and await s.get(Property, int(prop_id)) else None)
    return back(request, "/admin/tasks")


@router.post("/tasks/{task_id}", dependencies=[Depends(check_csrf)])
async def task_update(task_id: int, request: Request, me: Agent = Depends(current_admin), s: AsyncSession = Depends(get_session)):
    form = await request.form()
    t = await s.get(Task, task_id)
    if not t:
        raise HTTPException(404)
    if me.role == "moderator" and t.assignee_id != me.id and t.created_by_id != me.id:
        raise HTTPException(403, "Bu topshiriq sizniki emas")
    await set_task_status(s, t, str(form.get("status") or t.status), me, str(form.get("result") or "") or None)
    return back(request, "/admin/tasks")


# ---------- Tahlil ----------

@router.get("/analytics", response_class=HTMLResponse)
async def analytics(request: Request, p: str = "month", me: Agent = Depends(current_admin),
                    s: AsyncSession = Depends(get_session)):
    all_periods = periods()
    start, end, label = all_periods.get(p, all_periods["month"])
    st = await load_all()
    return render(
        request, "analytics.html", me=me, period=p, periods=all_periods, label=label,
        kpi=await kpi.agent_kpis(s, start, end), funnel=await kpi.funnel(s, start, end),
        sources=await kpi.sources(s, start, end), lost=await kpi.lost_reasons(s, start, end),
        pipeline=await kpi.pipeline(s, start, end), demand=await kpi.demand(s, start, end),
        market=await kpi.market(s), stale=await kpi.stale_listings(s, st["stale_listing_days"]),
        stale_days=st["stale_listing_days"], weights={k: st[f"kpi_w_{k}"] for k in
                                                     ("deals", "viewings", "leads", "speed", "tasks", "listings")},
    )
