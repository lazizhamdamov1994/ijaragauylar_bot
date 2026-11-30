"""CRM: lid yaratish, agentga taqsimlash, bosqichlar va KPI."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from html import escape
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.cache import notify
from nihol.config import get_env
from nihol.models import Agent, Lead, LeadEvent, LeadStage, Property
from nihol.services import integrations
from nihol.services.settings import cfg

STAGE_LABELS = {
    "new": "Yangi", "contacted": "Bog'lanildi", "viewing": "Ko'rsatuv",
    "negotiation": "Muzokara", "won": "Bitim ✅", "lost": "Rad etildi",
}
SOURCE_LABELS = {"bot": "Bot", "site": "Sayt", "channel": "Kanal", "phone": "Telefon", "api": "API (tashqi tizim)",
                 "other": "Boshqa"}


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

    await integrations.emit("lead.created", integrations.lead_data(lead))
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
                    deal_amount: int | None = None, lost_reason: str | None = None) -> None:
    if stage not in STAGE_LABELS or stage == lead.stage:
        return
    now = datetime.now(UTC)
    if not lead.first_contact_at and agent_id:  # agentning lidga birinchi harakati = javob vaqti (KPI)
        lead.first_contact_at = now
    lead.stage = stage
    if stage in (LeadStage.won.value, LeadStage.lost.value):
        lead.closed_at = now
        lead.next_action_at = None  # yopilgan lidda keyingi qadam kerak emas
    if deal_amount:
        lead.deal_amount_usd = deal_amount
    if stage == LeadStage.lost.value and lost_reason:
        lead.lost_reason = lost_reason[:32]
    text = STAGE_LABELS[stage] + (f" — {lost_reason}" if stage == "lost" and lost_reason else "")
    s.add(LeadEvent(lead_id=lead.id, agent_id=agent_id, type="stage", text=text))
    await s.commit()
    await integrations.emit("lead.stage_changed", integrations.lead_data(lead))


async def set_next_action(s: AsyncSession, lead: Lead, text: str, at: datetime, agent_id: int | None) -> None:
    """Keyingi qadam (follow-up). Har bir ochiq lidda bo'lishi kerak — aks holda mijoz unutiladi."""
    lead.next_action, lead.next_action_at, lead.next_action_reminded = text[:160], at, False
    if not lead.first_contact_at and agent_id:
        lead.first_contact_at = datetime.now(UTC)
    when = at.astimezone(ZoneInfo(get_env().timezone))
    s.add(LeadEvent(lead_id=lead.id, agent_id=agent_id, type="next", text=f"{text[:160]} — {when:%d.%m %H:%M}"))
    await s.commit()


async def add_event(s: AsyncSession, lead: Lead, type_: str, text: str, agent_id: int | None) -> None:
    """Izoh yoki qo'ng'iroq yozuvi. Agentning birinchi harakati javob vaqti sifatida hisoblanadi."""
    if not lead.first_contact_at and agent_id and type_ in ("call", "note"):
        lead.first_contact_at = datetime.now(UTC)
    s.add(LeadEvent(lead_id=lead.id, agent_id=agent_id, type=type_, text=text[:2000]))
    await s.commit()


EVENT_LABELS = {"created": "Yaratildi", "stage": "Bosqich", "note": "Izoh", "call": "Qo'ng'iroq", "assign": "Biriktirildi",
                "next": "Keyingi qadam", "viewing": "Ko'rsatuv", "task": "Topshiriq"}


def lead_score(lead: Lead, now: datetime | None = None) -> tuple[int, str]:
    """Lid bahosi (0–100): qaysi mijozga birinchi navbatda vaqt ajratish kerakligini ko'rsatadi.

    Mezonlar ochiq: aniq obyektga qiziqqan, ism+telefon, byudjet aytilgan, bosqich ilgarilagan, yangi murojaat.
    """
    now = now or datetime.now(UTC)
    score = 0
    score += 25 if lead.property_id else 0
    score += 10 if lead.name else 0
    score += 15 if lead.budget_usd else 0
    score += {"new": 5, "contacted": 15, "viewing": 30, "negotiation": 40}.get(lead.stage, 0)
    age_h = (now - lead.created_at).total_seconds() / 3600 if lead.created_at else 999
    score += 10 if age_h < 24 else 5 if age_h < 72 else 0
    score = min(score, 100)
    label = "🔥 Issiq" if score >= 60 else "🌤 Iliq" if score >= 35 else "❄️ Sovuq"
    return score, label


def month_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    tz = ZoneInfo(get_env().timezone)
    now = (now or datetime.now(tz)).astimezone(tz)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    return start, end
