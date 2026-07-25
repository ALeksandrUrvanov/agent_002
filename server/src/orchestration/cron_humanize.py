"""Разбор поля day-of-week в cron для человекочитаемых подписей."""

from __future__ import annotations


def cron_dow_is_weekdays(dow: str) -> bool:
    """True, если расписание — понедельник–пятница (в т.ч. MON,TUE,WED,THU,FRI)."""
    s = (dow or "").strip().upper().replace(" ", "")
    if not s or s == "*":
        return False
    if s in {"MON-FRI", "1-5"}:
        return True
    parts = [p.strip() for p in s.split(",") if p.strip()]
    if len(parts) == 5 and set(parts) == {"MON", "TUE", "WED", "THU", "FRI"}:
        return True
    if len(parts) == 5 and all(p.isdigit() for p in parts) and set(parts) == {"1", "2", "3", "4", "5"}:
        return True
    return False
