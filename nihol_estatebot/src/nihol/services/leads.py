"""CRM: lid yaratish, agentga taqsimlash, bosqichlar va KPI."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from html import escape
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.cache import notify
from nihol.config import get_env
from nihol.models import Agent, Lead, LeadEvent, LeadStage, Property, Viewing
from nihol.services.settings import cfg

STAGE_LABELS = {
    "new": "Yangi", "contacted": "Bog'lanildi", "viewing": "Ko'rsatuv",
    "negotiation": "Muzokara", "won": "Bitim ✅", "lost": "Rad etildi",
}
SOURCE_LABELS = {"bot": "Bot", "site": "Sayt", "channel": "Kanal", "phone": "Telefon", "other": "Boshqa"}


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 9:
        digits = "998" + digits
    if len(digits) == 12 and digits.startswith("998"):
        return f"+{digits}"
    return None


async def _pick_agent(s: AsyncSession, prop: Property | None) -> Agent | None:
    mode = await cfg("lead_assign_mode")
    if mode == "manual":
        return None
    if mode == "owner" and prop and prop.agent_id:
        agent = await s.get(Agent, prop.agent_id)
        if agent and agent.is_active:
            return agent
    # round_robin (va owner bo'lmasa zaxira): eng uzoq vaqt lid olmagan faol agent
    stmt = (
        select(Agent).where(Agent.is_active.is_(True), Agent.tg_id.is_not(None))
        .order_by(Agent.last_assigned_at.asc().nulls_first(), Agent.id)
        .limit(1).with_for_update(skip_locked=True)
    )
    return (await s.execute(stmt)).scalars().first()


async def create_lead(
    s: AsyncSession, *, phone: str, name: str | None, source: str, kind: str = "buy",
    property_id: int | None = None, user_id: int | None = None, note: str | None = None,
    payload: dict | None = None,
) -> Lead:
    prop = await s.get(Property, property_id) if property_id else None
    agent = await _pick_agent(s, prop)

    lead = Lead(
        phone=phone, name=name, source=source, kind=kind, property_id=property_id,
        user_id=user_id, note=note, payload=payload, agent_id=agent.id if agent else None,
    )
    s.add(lead)
    if agent:
        agent.last_assigned_at = datetime.now(UTC)
    await s.flush()
    s.add(LeadEvent(lead_id=lead.id, agent_id=lead.agent_id, type="created", text=f"Manba: {source}"))
    await s.commit()

    text = _lead_text(lead, prop, agent)
    await notify(text, chat_id=None, lead_id=lead.id, to="leads")  # lidlar guruhi
    if agent and agent.tg_id:
        await notify(text, chat_id=agent.tg_id, lead_id=lead.id, buttons="lead")
    return lead


def _lead_text(lead: Lead, prop: Property | None, agent: Agent | None) -> str:
    kind = "🏷 Uy sotish arizasi" if lead.kind == "sell" else "🔥 Yangi lid"
    lines = [f"<b>{kind} #{lead.id}</b>", f"👤 {escape(lead.name or '—')}", f"📞 {lead.phone}",
             f"📍 Manba: {SOURCE_LABELS.get(lead.source, lead.source)}"]
    if prop:
        lines.append(f'🏠 <a href="{get_env().base_url}/uy/{prop.id}">#{prop.id} {escape(prop.title)}</a>')
    if lead.note:
        lines.append(f"💬 {escape(lead.note)}")
    lines.append(f"👔 Agent: {escape(agent.full_name) if agent else '<i>biriktirilmagan</i>'}")
    return "\n".join(lines)


async def set_stage(s: AsyncSession, lead: Lead, stage: str, agent_id: int | None = None,
                    deal_amount: int | None = None) -> None:
    if stage not in STAGE_LABELS or stage == lead.stage:
        return
    now = datetime.now(UTC)
    if not lead.first_contact_at and agent_id:  # agentning lidga birinchi harakati = javob vaqti (KPI)
        lead.first_contact_at = now
    lead.stage = stage
    if stage in (LeadStage.won.value, LeadStage.lost.value):
        lead.closed_at = now
    if deal_amount:
        lead.deal_amount_usd = deal_amount
    s.add(LeadEvent(lead_id=lead.id, agent_id=agent_id, type="stage", text=STAGE_LABELS[stage]))
    await s.commit()


def month_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    tz = ZoneInfo(get_env().timezone)
    now = (now or datetime.now(tz)).astimezone(tz)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    return start, end


async def kpi(s: AsyncSession, start: datetime, end: datetime) -> list[dict]:
    """Har bir agent bo'yicha oylik KPI: lidlar, ko'rsatuvlar, bitimlar, javob tezligi, konversiya."""
    in_period = and_(Lead.created_at >= start, Lead.created_at < end)
    lead_rows = (await s.execute(
        select(
            Lead.agent_id,
            func.count(Lead.id),
            func.count(case((Lead.stage == "won", 1))),
            func.coalesce(func.sum(case((Lead.stage == "won", Lead.deal_amount_usd))), 0),
        ).where(in_period).group_by(Lead.agent_id)
    )).all()
    # Javob tezligi: vaqt ayirmasini Python'da hisoblaymiz (SQLite va PostgreSQL'da bir xil ishlashi uchun)
    resp: dict[int | None, list[float]] = {}
    for agent_id, created, first in (await s.execute(
        select(Lead.agent_id, Lead.created_at, Lead.first_contact_at)
        .where(in_period, Lead.first_contact_at.is_not(None))
    )).all():
        resp.setdefault(agent_id, []).append((first - created).total_seconds() / 60)
    view_rows = (await s.execute(
        select(Viewing.agent_id, func.count(Viewing.id))
        .where(Viewing.scheduled_at >= start, Viewing.scheduled_at < end, Viewing.status != "cancelled")
        .group_by(Viewing.agent_id)
    )).all()
    leads = {r[0]: (*r, (sum(resp[r[0]]) / len(resp[r[0]])) if resp.get(r[0]) else None) for r in lead_rows}
    views = dict(view_rows)

    out = []
    for a in (await s.execute(select(Agent).where(Agent.is_active.is_(True)).order_by(Agent.full_name))).scalars():
        _, n_leads, n_won, revenue, avg_resp = leads.get(a.id, (a.id, 0, 0, 0, None))
        n_views = views.get(a.id, 0)

        def pct(v: int, t: int) -> int | None:
            return round(v * 100 / t) if t else None

        out.append({
            "agent": a, "leads": n_leads, "viewings": n_views, "deals": n_won, "revenue": int(revenue or 0),
            "commission": int((revenue or 0) * (a.commission_percent or 0) / 100),
            "avg_response_min": round(avg_resp) if avg_resp is not None else None,
            "conversion": pct(n_won, n_leads),
            "plan_leads": pct(n_leads, a.target_leads), "plan_viewings": pct(n_views, a.target_viewings),
            "plan_deals": pct(n_won, a.target_deals),
        })
    return out
