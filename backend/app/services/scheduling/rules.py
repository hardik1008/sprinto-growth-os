"""Meeting slot rules (Agent 14). Pure functions: no I/O, so they can be pinned by tests.

Defaults follow the Growth Lead's rules: 30-minute calls, Monday–Friday, 10:00–18:00 Asia/Kolkata, never back to
back (a buffer of at least 5 minutes is enforced on both sides of every busy period, including our own meetings).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

MIN_BUFFER = 5  # "no back-to-back" holds even if someone sets the buffer to 0
GRID_MINUTES = 30


@dataclass(frozen=True)
class MeetingRules:
    minutes: int = 30
    buffer_minutes: int = 15
    day_start: time = time(10, 0)
    day_end: time = time(18, 0)
    tz: str = "Asia/Kolkata"
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)
    min_notice_hours: int = 12
    horizon_days: int = 10
    slots_to_offer: int = 3

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.tz)

    @property
    def buffer(self) -> timedelta:
        return timedelta(minutes=max(MIN_BUFFER, self.buffer_minutes))

    @property
    def length(self) -> timedelta:
        return timedelta(minutes=self.minutes)


def rules_from_settings(settings: dict | None) -> MeetingRules:
    o = (settings or {}).get("outreach") or {}
    m = (settings or {}).get("meetings") or {}

    def hm(v, default):
        try:
            h, mi = (int(x) for x in str(v).split(":"))
            return time(h, mi)
        except (ValueError, TypeError):
            return default

    tz = m.get("timezone") or "Asia/Kolkata"
    try:
        ZoneInfo(tz)
    except (KeyError, ValueError):
        tz = "Asia/Kolkata"
    return MeetingRules(
        minutes=int(o.get("meeting_minutes") or 30), buffer_minutes=int(m.get("buffer_minutes", 15)),
        day_start=hm(m.get("day_start"), time(10, 0)), day_end=hm(m.get("day_end"), time(18, 0)), tz=tz,
        min_notice_hours=int(m.get("min_notice_hours", 12)), horizon_days=int(m.get("horizon_days", 10)),
        slots_to_offer=int(m.get("slots_to_offer", 3)))


Interval = tuple[datetime, datetime]


def _overlaps(a: Interval, b: Interval) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def slot_problems(start: datetime, rules: MeetingRules, busy: list[Interval], now: datetime) -> list[str]:
    """Every rule the slot breaks (empty list = bookable)."""
    if start.tzinfo is None:
        return ["The time has no time zone"]
    end = start + rules.length
    local_s, local_e = start.astimezone(rules.zone), end.astimezone(rules.zone)
    out = []
    if local_s.weekday() not in rules.weekdays:
        out.append("Not a working day (Monday–Friday)")
    if local_s.time() < rules.day_start or local_e.time() > rules.day_end or local_e.date() != local_s.date():
        out.append(f"Outside {rules.day_start:%H:%M}–{rules.day_end:%H:%M} {rules.tz}")
    if start < now + timedelta(hours=rules.min_notice_hours):
        out.append(f"Less than {rules.min_notice_hours} hours from now")
    padded = (start - rules.buffer, end + rules.buffer)
    if any(_overlaps(padded, b) for b in busy):
        clash = any(_overlaps((start, end), b) for b in busy)
        out.append("The calendar is busy then" if clash
                   else f"Back to back with another meeting (needs {int(rules.buffer.total_seconds() // 60)} min gap)")
    return out


def free_slots(rules: MeetingRules, busy: list[Interval], now: datetime, n: int | None = None) -> list[datetime]:
    """Up to n bookable starts on a 30-minute grid, spread over different days first (one per day, earliest
    sensible time), then filled from the earliest remaining."""
    n = n or rules.slots_to_offer
    zone = rules.zone
    candidates: list[datetime] = []
    day = now.astimezone(zone).date()
    for _ in range(rules.horizon_days + 1):
        t = datetime.combine(day, rules.day_start, tzinfo=zone)
        last = datetime.combine(day, rules.day_end, tzinfo=zone) - rules.length
        while t <= last:
            s = t.astimezone(UTC)
            if not slot_problems(s, rules, busy, now):
                candidates.append(s)
            t += timedelta(minutes=GRID_MINUTES)
        day += timedelta(days=1)
    by_day: dict = {}
    for s in candidates:
        by_day.setdefault(s.astimezone(zone).date(), []).append(s)
    # one per day first: the first slot from 11:00 (late morning), else the day's first slot
    picked = [next((s for s in day_slots if s.astimezone(zone).time() >= time(11, 0)), day_slots[0])
              for day_slots in by_day.values()][:n]
    picked += [s for s in candidates if s not in picked][: n - len(picked)]
    return sorted(picked[:n])


def format_slot(start: datetime, rules: MeetingRules) -> str:
    s = start.astimezone(rules.zone)
    e = (start + rules.length).astimezone(rules.zone)
    abbr = "IST" if rules.tz == "Asia/Kolkata" else s.tzname()
    return f"{s:%A %-d %B}, {s:%H:%M}–{e:%H:%M} {abbr}"
