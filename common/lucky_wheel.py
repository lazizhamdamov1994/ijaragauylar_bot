"""
Omad g'ildiragi - markaziy (bot HAM, veb WebApp HAM ishlatadigan) yutuq
aniqlash mantig'i. Bitta joyda bo'lishi MUHIM: bot va WebApp ikkalasi ham
aynan BIR XIL qoidalar bilan ishlashi kerak, aks holda ikki joyda ikki xil
natija chiqishi mumkin edi.

QOIDALAR (admin bilan kelishilgan):
  - Bitta foydalanuvchi BIR KUNDA faqat BIR MARTA yutishi mumkin (qolgan
    urinishlari bo'lsa ham, bugun allaqachon yutgan bo'lsa - endi faqat
    yutqazadi).
  - Har bir yutuq turi uchun QAT'IY davriy "joy" (slot) soni bor - shu
    joylar tugagach, o'sha davr tugamaguncha boshqa HECH KIM shu turdagi
    yutuqni yutolmaydi:
      * 1 kunlik Limit  - kuniga N kishi (standart 2)
      * 1 marta bepul ko'rish - kuniga N kishi (standart 2)
      * 5 kunlik Limit  - haftasiga 1 kishi, FAQAT hafta oxirida (shanba/yakshanba)
      * 30 kunlik SUPER - oyiga 1 kishi
"""
import random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from common.db import (
    count_prize_winners_since,
    count_today_lucky_wheel_spins,
    get_lucky_wheel_streak_days,
    get_setting,
    grant_bonus_subscription_days,
    grant_bonus_view,
    record_lucky_wheel_spin,
    user_already_won_today,
)

TASHKENT_TZ = ZoneInfo("Asia/Tashkent")

PRIZE_LABELS = {
    "none": "Yutqazdingiz",
    "view_1": "1 marta bepul telefon ko'rish",
    "limit_1": "1 kunlik BEPUL Limit",
    "limit_5": "5 kunlik BEPUL Limit",
    "limit_30": "30 kunlik SUPER Limit",
}

# Tartib MUHIM: eng qimmatlisidan eng arzoniga - bitta urinishda faqat
# BITTA tur tekshiriladi va chiqsa darhol to'xtaydi (ustunlik tartibi).
_TIERS = [
    ("limit_30", 30, "lucky_wheel_chance_limit30", "monthly", "lucky_wheel_monthly_cap_limit30"),
    ("limit_5", 5, "lucky_wheel_chance_limit5", "weekly", "lucky_wheel_weekly_cap_limit5"),
    ("limit_1", 1, "lucky_wheel_chance_limit1", "daily", "lucky_wheel_daily_cap_limit1"),
    ("view_1", 0, "lucky_wheel_chance_view1", "daily", "lucky_wheel_daily_cap_view1"),
]

# Ketma-ket necha kun o'ynagani uchun BUGUNGI qo'shimcha urinish soni -
# doimiy qatnashuvchilarni rag'batlantirish uchun (mavjud lucky_wheel_spins
# jadvalidan hisoblanadi, alohida jadval shart emas).
_STREAK_BONUS_TIERS = [(7, 2), (3, 1)]  # (kamida N kun ketma-ket, +M urinish)


def _streak_bonus_attempts(user_id: int, today: str) -> int:
    streak = get_lucky_wheel_streak_days(user_id, today)
    for min_days, bonus in _STREAK_BONUS_TIERS:
        if streak >= min_days:
            return bonus
    return 0


def today_tashkent() -> str:
    return datetime.now(TASHKENT_TZ).strftime("%Y-%m-%d")


def _period_start(period: str, today_dt: datetime) -> str:
    if period == "daily":
        return today_dt.strftime("%Y-%m-%d")
    if period == "weekly":
        monday = today_dt - timedelta(days=today_dt.weekday())
        return monday.strftime("%Y-%m-%d")
    if period == "monthly":
        return today_dt.strftime("%Y-%m-01")
    raise ValueError(period)


def _is_weekend(today_dt: datetime) -> bool:
    # Python: Monday=0 ... Sunday=6. "Hafta oxiri" = shanba(5)/yakshanba(6).
    return today_dt.weekday() in (5, 6)


def draw_prize(user_id: int, full_name: str, username: str) -> dict:
    """Bitta urinishni hisoblaydi, darhol bazaga yozadi va yutuq bo'lsa
    DARHOL beradi (Limit kuni qo'shadi yoki bonus ko'rish beradi).

    Natija:
      {"status": "no_attempts"} - bugungi (bonus bilan) urinishlar tugagan,
        hech narsa yozilmaydi/berilmaydi.
      {"status": "ok", "prize_type", "prize_days", "label", "expire_at",
       "remaining_attempts", "max_attempts"} - urinish hisoblandi."""
    today = today_tashkent()
    today_dt = datetime.now(TASHKENT_TZ)

    base_attempts = int(get_setting("lucky_wheel_attempts_per_day", "3") or "3")
    streak_bonus = _streak_bonus_attempts(user_id, today)
    max_attempts = base_attempts + streak_bonus
    used = count_today_lucky_wheel_spins(user_id, today)
    if used >= max_attempts:
        return {"status": "no_attempts", "max_attempts": max_attempts}

    prize_type, prize_days = "none", 0
    if not user_already_won_today(user_id, today):
        for ptype, pdays, chance_key, period, cap_key in _TIERS:
            if period == "weekly" and not _is_weekend(today_dt):
                continue
            cap = int(get_setting(cap_key, "1") or "1")
            since = _period_start(period, today_dt)
            if count_prize_winners_since(ptype, since) >= cap:
                continue
            chance_percent = float(get_setting(chance_key, "0") or "0")
            if random.random() * 100 < chance_percent:
                prize_type, prize_days = ptype, pdays
                break

    record_lucky_wheel_spin(user_id, full_name, username, today, prize_days, prize_type)

    expire_at = None
    if prize_type in ("limit_1", "limit_5", "limit_30"):
        expire_at = grant_bonus_subscription_days(user_id, prize_days)
    elif prize_type == "view_1":
        grant_bonus_view(user_id)

    return {
        "status": "ok",
        "prize_type": prize_type,
        "prize_days": prize_days,
        "label": PRIZE_LABELS[prize_type],
        "expire_at": expire_at,
        "remaining_attempts": max_attempts - used - 1,
        "max_attempts": max_attempts,
    }
