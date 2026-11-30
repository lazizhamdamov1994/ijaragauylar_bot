"""Topshiriqlar: yaratish, holat, eslatmalar (worker), intizom KPI'si."""
from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from nihol.cache import notify
from nihol.config import get_env
from nihol.models import Agent, LeadEvent, Task

PRIORITY_LABELS = {"urgent": "🔴 Shoshilinch", "high": "🟠 Muhim", "normal": "🟢 Oddiy", "low": "⚪️ Past"}
STATUS_LABELS = {"open": "Yangi", "in_progress": "Jarayonda", "done": "Bajarildi ✅", "cancelled": "Bekor qilindi"}


def local(dt: datetime | None, fmt: str = "%d.%m %H:%M") -> str:
    return dt.astimezone(ZoneInfo(get_env().timezone)).strftime(fmt) if dt else "muddatsiz"


def task_text(t: Task, head: str = "📌 Yangi topshiriq") -> str:
    lines = [f"<b>{head} #{t.id}</b>", f"<b>{escape(t.title)}</b>"]
    if t.description:
        lines.append(escape(t.description[:800]))
    lines.append(f"{PRIORITY_LABELS.get(t.priority, t.priority)} · ⏰ {local(t.due_at)}")
    if t.created_by:
        lines.append(f"👤 Topshiriq berdi: {escape(t.created_by.full_name)}")
    if t.lead_id:
        lines.append(f"🔗 Lid #{t.lead_id}")
    if t.property_id:
        lines.append(f"🏠 {get_env().base_url}/uy/{t.property_id}")
    return "\n".join(lines)


def task_kb(t: Task) -> list:
    return [[("⏳ Jarayonda", f"task:{t.id}:in_progress"), ("✅ Bajarildi", f"task:{t.id}:done")]]


async def create_task(s: AsyncSession, *, title: str, assignee: Agent | None, created_by: Agent | None,
                      due_at: datetime | None, priority: str = "normal", description: str | None = None,
                      lead_id: int | None = None, property_id: int | None = None) -> Task:
    t = Task(title=title[:200], description=(description or "").strip()[:4000] or None,
             assignee_id=assignee.id if assignee else None, created_by_id=created_by.id if created_by else None,
             due_at=due_at, priority=priority if priority in PRIORITY_LABELS else "normal",
             lead_id=lead_id, property_id=property_id)
    s.add(t)
    await s.flush()
    if lead_id:
        s.add(LeadEvent(lead_id=lead_id, agent_id=created_by.id if created_by else None, type="task",
                        text=f"#{t.id} {title[:150]} → {assignee.full_name if assignee else '—'}"))
    await s.commit()
    await s.refresh(t, ["assignee", "created_by"])
    if assignee and assignee.tg_id:  # o'ziga yozgan topshiriq ham eslatma sifatida keladi
        await notify(task_text(t), chat_id=assignee.tg_id, kb=task_kb(t))
    return t


async def set_task_status(s: AsyncSession, t: Task, status: str, by: Agent | None, result: str | None = None) -> None:
    if status not in STATUS_LABELS or status == t.status:
        return
    t.status = status
    if result:
        t.result = result[:2000]
    if status == "done":
        t.done_at = datetime.now(UTC)
    await s.commit()
    if status == "done" and t.created_by and t.created_by.tg_id and (not by or by.id != t.created_by_id):
        late = t.due_at and t.done_at > t.due_at
        await notify(f"✅ Topshiriq bajarildi #{t.id}: <b>{escape(t.title)}</b>\n"
                     f"👔 {escape(by.full_name if by else '—')}" + (" · ⚠️ muddatidan kech" if late else " · o'z vaqtida"),
                     chat_id=t.created_by.tg_id)
