"""KPI va tahlil: xodimlar samaradorligi, sotuv voronkasi, manbalar, bozor narxlari.

Metodika (ko'chmas mulk agentliklarida qo'llanadigan amaliyot asosida):
  * Bitim — asosiy natija, lekin uni oldindan ko'rsatadigan "yetakchi ko'rsatkichlar" ham baholanadi:
    lidlar bilan ishlash, javob tezligi (speed-to-lead), ko'rsatuvlar, yangi obyekt jalb qilish, intizom.
  * Har bir ko'rsatkich oylik reja bilan solishtiriladi (0–100%), keyin admin panelda berilgan vaznlar bo'yicha
    yagona KPI ball (0–100) va baho (A/B/C/D) hisoblanadi. Reja qo'yilmagan ko'rsatkich ballga ta'sir qilmaydi.
  * Hamma hisob Python'da yoki oddiy SQL bilan — SQLite va PostgreSQL'da bir xil ishlaydi.
"""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from nihol.models import Agent, Lead, LeadEvent, Property, SavedSearch, Task, Viewing
from nihol.services.settings import load_all

GRADES = [(90, "A", "A'lo"), (75, "B", "Yaxshi"), (60, "C", "Qoniqarli"), (0, "D", "Past")]


def grade(score: int | None) -> tuple[str, str]:
    if score is None:
        return "—", "Ma'lumot yetarli emas"
    return next((g, label) for limit, g, label in GRADES if score >= limit)


def pct(part: float, total: float) -> int | None:
    return round(part * 100 / total) if total else None


def plan_pct(actual: float, target: float) -> int | None:
    """Reja bajarilishi (100% dan oshishi mumkin — ko'rsatish uchun)."""
    return round(actual * 100 / target) if target else None


async def agent_kpis(s: AsyncSession, start: datetime, end: datetime) -> list[dict]:
    """Har bir faol xodim bo'yicha davr KPI'si va yagona ball. Eng yaxshisi birinchi."""
    st = await load_all()
    sla = st["lead_sla_minutes"]
    now = datetime.now(UTC)
    weights = {k: st[f"kpi_w_{k}"] for k in ("deals", "viewings", "leads", "speed", "tasks", "listings")}

    agents = (await s.execute(select(Agent).where(Agent.is_active.is_(True)))).scalars().all()

    # Lidlar (davrda kelgan)
    leads = defaultdict(lambda: {"n": 0, "contacted": 0, "sla_ok": 0, "resp": []})
    for agent_id, created, first in (await s.execute(
            select(Lead.agent_id, Lead.created_at, Lead.first_contact_at)
            .where(Lead.created_at >= start, Lead.created_at < end))).all():
        d = leads[agent_id]
        d["n"] += 1
        if first:
            d["contacted"] += 1
            minutes = (first - created).total_seconds() / 60
            d["resp"].append(minutes)
            d["sla_ok"] += minutes <= sla

    # Bitimlar (davrda yopilgan)
    deals = defaultdict(lambda: {"n": 0, "revenue": 0})
    for agent_id, amount in (await s.execute(
            select(Lead.agent_id, Lead.deal_amount_usd)
            .where(Lead.stage == "won", Lead.closed_at >= start, Lead.closed_at < end))).all():
        deals[agent_id]["n"] += 1
        deals[agent_id]["revenue"] += amount or 0

    views = dict((await s.execute(
        select(Viewing.agent_id, func.count(Viewing.id))
        .where(Viewing.scheduled_at >= start, Viewing.scheduled_at < end, Viewing.status != "cancelled")
        .group_by(Viewing.agent_id))).all())
    listings = dict((await s.execute(
        select(Property.agent_id, func.count(Property.id))
        .where(Property.created_at >= start, Property.created_at < end, Property.status != "draft")
        .group_by(Property.agent_id))).all())
    activity = dict((await s.execute(
        select(LeadEvent.agent_id, func.count(LeadEvent.id))
        .where(LeadEvent.created_at >= start, LeadEvent.created_at < end).group_by(LeadEvent.agent_id))).all())

    # Topshiriqlar: muddati davrga to'g'ri kelgan (va allaqachon kelgan) topshiriqlar
    tasks = defaultdict(lambda: {"due": 0, "on_time": 0, "overdue_open": 0})
    for t in (await s.execute(select(Task).where(
            Task.status != "cancelled", Task.due_at >= start, Task.due_at < min(end, now)))).unique().scalars():
        d = tasks[t.assignee_id]
        d["due"] += 1
        if t.status == "done" and t.done_at and t.done_at <= t.due_at:
            d["on_time"] += 1
    for assignee_id, n in (await s.execute(
            select(Task.assignee_id, func.count(Task.id))
            .where(Task.status.in_(("open", "in_progress")), Task.due_at < now).group_by(Task.assignee_id))).all():
        tasks[assignee_id]["overdue_open"] = n

    out = []
    for a in agents:
        ld, dl, tk = leads.get(a.id, leads.default_factory()), deals.get(a.id, deals.default_factory()), \
            tasks.get(a.id, tasks.default_factory())
        n_views, n_list = views.get(a.id, 0), listings.get(a.id, 0)
        if a.role != "agent" and not (ld["n"] or dl["n"] or n_views or n_list or tk["due"]):
            continue  # rahbar/admin sotuv bilan shug'ullanmasa reytingda ko'rsatilmaydi

        def capped(actual: float, target: float) -> float | None:
            return min(actual / target, 1.0) * 100 if target else None

        comps = {
            "deals": capped(dl["n"], a.target_deals),
            "viewings": capped(n_views, a.target_viewings),
            "leads": pct(ld["contacted"], ld["n"]),
            "speed": pct(ld["sla_ok"], ld["contacted"]),
            "tasks": pct(tk["on_time"], tk["due"]),
            "listings": capped(n_list, a.target_listings),
        }
        used = {k: v for k, v in comps.items() if v is not None and weights[k] > 0}
        score = round(sum(weights[k] * v for k, v in used.items()) / sum(weights[k] for k in used)) if used else None
        g, g_label = grade(score)
        out.append({
            "agent": a, "score": score, "grade": g, "grade_label": g_label, "components": comps,
            "leads": ld["n"], "contacted": ld["contacted"], "sla_ok": ld["sla_ok"],
            "avg_response_min": round(sum(ld["resp"]) / len(ld["resp"])) if ld["resp"] else None,
            "viewings": n_views, "deals": dl["n"], "revenue": dl["revenue"],
            "commission": round(dl["revenue"] * (a.commission_percent or 0) / 100),
            "listings": n_list, "activity": activity.get(a.id, 0),
            "tasks_due": tk["due"], "tasks_on_time": tk["on_time"], "tasks_overdue": tk["overdue_open"],
            "conversion": pct(dl["n"], ld["n"]), "view_conversion": pct(dl["n"], n_views),
            "plan_leads": plan_pct(ld["n"], a.target_leads), "plan_viewings": plan_pct(n_views, a.target_viewings),
            "plan_deals": plan_pct(dl["n"], a.target_deals), "plan_listings": plan_pct(n_list, a.target_listings),
        })
    out.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), -r["deals"], r["agent"].full_name))
    return out


async def funnel(s: AsyncSession, start: datetime, end: datetime) -> dict:
    """Voronka: davrda kelgan lidlar qaysi bosqichgacha yetgan (bosqichlar ketma-ket deb hisoblanadi)."""
    order = ["new", "contacted", "viewing", "negotiation", "won"]
    counts = Counter(dict((await s.execute(
        select(Lead.stage, func.count()).where(Lead.created_at >= start, Lead.created_at < end)
        .group_by(Lead.stage))).all()))
    total = sum(counts.values())
    reached, acc = {}, 0
    for st in reversed(order):  # "negotiation" ga yetgan = negotiation + won, va hokazo
        acc += counts.get(st, 0)
        reached[st] = acc
    reached["new"] = total
    steps = [{"stage": st, "count": reached[st], "of_total": pct(reached[st], total)} for st in order]
    for i in range(1, len(steps)):
        steps[i]["from_prev"] = pct(steps[i]["count"], steps[i - 1]["count"])
    return {"total": total, "lost": counts.get("lost", 0), "steps": steps, "raw": dict(counts)}


async def sources(s: AsyncSession, start: datetime, end: datetime) -> list[dict]:
    rows = (await s.execute(
        select(Lead.source, func.count(Lead.id), func.count(Lead.id).filter(Lead.stage == "won"))
        .where(Lead.created_at >= start, Lead.created_at < end).group_by(Lead.source))).all()
    return sorted(({"source": src, "leads": n, "won": w, "conversion": pct(w, n)} for src, n, w in rows),
                  key=lambda r: -r["leads"])


async def lost_reasons(s: AsyncSession, start: datetime, end: datetime) -> list[tuple[str, int]]:
    rows = (await s.execute(
        select(Lead.lost_reason, func.count()).where(
            Lead.stage == "lost", Lead.closed_at >= start, Lead.closed_at < end).group_by(Lead.lost_reason))).all()
    return sorted(((r or "Ko'rsatilmagan", n) for r, n in rows), key=lambda x: -x[1])


async def pipeline(s: AsyncSession, start: datetime, end: datetime) -> dict:
    """Ochiq lidlar (hali yopilmagan) va ularning potensial qiymati, bitimgacha o'rtacha kunlar."""
    now = datetime.now(UTC)
    open_rows = (await s.execute(
        select(Lead.stage, Property.price_usd, Property.deal, Lead.next_action_at)
        .outerjoin(Property, Property.id == Lead.property_id)
        .where(Lead.stage.not_in(("won", "lost"))))).all()
    value = sum(price or 0 for _, price, deal, _ in open_rows if deal == "sale")
    no_next = sum(1 for st, _, _, nxt in open_rows if st != "new" and nxt is None)
    overdue = sum(1 for _, _, _, nxt in open_rows if nxt is not None and nxt < now)
    closed = (await s.execute(select(Lead.created_at, Lead.closed_at).where(
        Lead.stage == "won", Lead.closed_at >= start, Lead.closed_at < end))).all()
    days = [(c - a).total_seconds() / 86400 for a, c in closed if a and c]
    return {"open": len(open_rows), "value": value, "no_next_action": no_next, "overdue_next_action": overdue,
            "avg_days_to_close": round(statistics.mean(days), 1) if days else None}


async def market(s: AsyncSession) -> dict:
    """Bozor tahlili (o'z bazamiz bo'yicha): tumanlarda 1 m² narxi va o'rtacha ijara.

    Rieltor narxni belgilashda (CMA — qiyosiy bozor tahlili) va egasi bilan muzokarada shu raqamlarga tayanadi.
    """
    sale = defaultdict(list)
    for district, price, area in (await s.execute(
            select(Property.district, Property.price_usd, Property.area_m2).where(
                Property.deal == "sale", Property.prop_type == "apartment", Property.area_m2 > 0,
                Property.status.in_(("published", "reserved", "sold"))))).all():
        sale[district].append(price / area)
    rent = defaultdict(list)
    for district, price in (await s.execute(
            select(Property.district, Property.price_usd).where(
                Property.deal == "rent", Property.status.in_(("published", "reserved", "sold"))))).all():
        rent[district].append(price)
    districts = sorted(set(sale) | set(rent))
    rows = []
    for d in districts:
        rows.append({
            "district": d,
            "sale_m2": round(statistics.median(sale[d])) if sale[d] else None, "sale_n": len(sale[d]),
            "rent_month": round(statistics.median(rent[d])) if rent[d] else None, "rent_n": len(rent[d]),
        })
    all_m2 = [x for v in sale.values() for x in v]
    return {"rows": rows, "city_m2": round(statistics.median(all_m2)) if all_m2 else None}


async def m2_benchmark(s: AsyncSession, p: Property) -> dict | None:
    """Bitta e'lon narxi tuman o'rtachasiga nisbatan (CMA). Faqat sotuvdagi kvartiralar uchun."""
    if p.deal != "sale" or not p.area_m2 or p.prop_type != "apartment":
        return None
    vals = [price / area for price, area in (await s.execute(
        select(Property.price_usd, Property.area_m2).where(
            Property.deal == "sale", Property.prop_type == "apartment", Property.district == p.district,
            Property.area_m2 > 0, Property.id != p.id,
            Property.status.in_(("published", "reserved", "sold"))))).all()]
    if len(vals) < 3:
        return None
    median = statistics.median(vals)
    own = p.price_usd / p.area_m2
    return {"own": round(own), "median": round(median), "diff_pct": round((own - median) * 100 / median), "n": len(vals)}


async def stale_listings(s: AsyncSession, days: int, limit: int = 20) -> list[dict]:
    """Uzoq sotilmay turgan e'lonlar: narxni qayta ko'rib chiqish yoki yangilash (rasm, tavsif) tavsiyasi."""
    before = datetime.now(UTC) - timedelta(days=days)
    lead_counts = dict((await s.execute(
        select(Lead.property_id, func.count(Lead.id)).where(Lead.property_id.is_not(None))
        .group_by(Lead.property_id))).all())
    props = (await s.execute(select(Property).where(
        Property.status == "published", Property.published_at < before)
        .order_by(Property.published_at.asc()).limit(limit * 3))).unique().scalars().all()
    out = []
    now = datetime.now(UTC)
    for p in props:
        n = lead_counts.get(p.id, 0)
        dom = (now - p.published_at).days
        if n >= 5:
            continue  # qiziqish bor — muammo narxda emas
        advice = ("Ko'rishlar bor, lid yo'q — narx bozordan yuqori bo'lishi mumkin" if p.views_count > 50 and n == 0
                  else "Ko'rishlar kam — rasm va sarlavhani yangilang, kanalga qayta chiqaring" if p.views_count < 20
                  else "Narxni 3–5% ga qayta ko'rib chiqishni egasiga taklif qiling")
        out.append({"p": p, "days": dom, "leads": n, "advice": advice})
        if len(out) >= limit:
            break
    return out


async def demand(s: AsyncSession, start: datetime, end: datetime) -> list[dict]:
    """Talab: qaysi tumanlarga lid ko'p keladi va mijozlar qaysi tumanga obuna bo'lgan."""
    leads = Counter(dict((await s.execute(
        select(Property.district, func.count(Lead.id)).join(Property, Property.id == Lead.property_id)
        .where(and_(Lead.created_at >= start, Lead.created_at < end)).group_by(Property.district))).all()))
    subs = Counter()
    for (params,) in (await s.execute(select(SavedSearch.params).where(SavedSearch.is_active.is_(True)))).all():
        if params and params.get("district"):
            subs[params["district"]] += 1
    supply = Counter(dict((await s.execute(
        select(Property.district, func.count(Property.id)).where(Property.status == "published")
        .group_by(Property.district))).all()))
    rows = [{"district": d, "leads": leads.get(d, 0), "subs": subs.get(d, 0), "supply": supply.get(d, 0)}
            for d in set(leads) | set(subs) | set(supply)]
    for r in rows:  # talab/taklif: 1 dan katta bo'lsa — shu tumanda obyekt yetishmaydi
        r["ratio"] = round((r["leads"] + r["subs"]) / r["supply"], 1) if r["supply"] else None
    return sorted(rows, key=lambda r: -(r["leads"] + r["subs"]))


async def daily_report_text(s: AsyncSession, tz) -> str:
    """Rahbar uchun kunlik hisobot (hisobot guruhiga yuboriladi)."""
    from html import escape

    from nihol.services.leads import month_bounds

    local_now = datetime.now(tz)
    day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    now = datetime.now(UTC)

    async def count(stmt) -> int:
        return (await s.execute(stmt)).scalar_one()

    new_leads = await count(select(func.count(Lead.id)).where(Lead.created_at >= day_start, Lead.created_at < day_end))
    untouched = await count(select(func.count(Lead.id)).where(Lead.stage == "new"))
    views_done = await count(select(func.count(Viewing.id)).where(
        Viewing.scheduled_at >= day_start, Viewing.scheduled_at < day_end, Viewing.status.in_(("planned", "done"))))
    won = (await s.execute(select(func.count(Lead.id), func.coalesce(func.sum(Lead.deal_amount_usd), 0)).where(
        Lead.stage == "won", Lead.closed_at >= day_start, Lead.closed_at < day_end))).one()
    new_props = await count(select(func.count(Property.id)).where(
        Property.created_at >= day_start, Property.created_at < day_end, Property.status != "draft"))
    overdue_tasks = await count(select(func.count(Task.id)).where(Task.status.in_(("open", "in_progress")), Task.due_at < now))
    overdue_next = await count(select(func.count(Lead.id)).where(
        Lead.next_action_at < now, Lead.stage.not_in(("won", "lost"))))
    start, end = month_bounds()
    top = [r for r in await agent_kpis(s, start, end) if r["score"] is not None][:3]
    lines = [f"📊 <b>Kunlik hisobot — {local_now:%d.%m.%Y}</b>", "",
             f"🔥 Yangi lidlar: <b>{new_leads}</b> (javob kutayotgan jami: {untouched})",
             f"🏠 Ko'rsatuvlar: <b>{views_done}</b>",
             f"✅ Bitimlar: <b>{won[0]}</b> · {won[1]:,} $".replace(",", " "),
             f"🆕 Yangi e'lonlar: <b>{new_props}</b>", "",
             f"⏰ Muddati o'tgan topshiriqlar: <b>{overdue_tasks}</b>",
             f"❔ Keyingi qadami kechikkan lidlar: <b>{overdue_next}</b>"]
    if top:
        lines += ["", "<b>Oy reytingi (KPI):</b>"]
        medals = ["🥇", "🥈", "🥉"]
        lines += [f"{medals[i]} {escape(r['agent'].full_name)} — {r['score']} ball, {r['deals']} bitim" for i, r in enumerate(top)]
    return "\n".join(lines)
