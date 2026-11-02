"""Minimal five-field cron matching (minute hour day-of-month month day-of-week), UTC.

Supports ``*``, numbers, lists (``1,15``), ranges (``1-5``) and steps (``*/15``, ``0-30/10``); day of
week 0–6 with 0 = Sunday (7 also means Sunday). When both day fields are restricted, a time matches if
EITHER matches (standard cron semantics). Used by command schedules (agent-readiness M4.2).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))


def _field(spec: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            raise ValueError("empty cron field")
        step = 1
        if "/" in part:
            part, s = part.split("/", 1)
            step = int(s)
            if step < 1:
                raise ValueError("cron step must be ≥ 1")
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            a, b = (int(x) for x in part.split("-", 1))
        else:
            a = b = int(part)
        if a < lo or b > hi or a > b:
            raise ValueError(f"cron value out of range {lo}-{hi}: {part}")
        out.update(range(a, b + 1, step))
    return out


def parse(expr: str) -> tuple:
    parts = (expr or "").split()
    if len(parts) != 5:
        raise ValueError("cron needs five fields: minute hour day-of-month month day-of-week")
    fields = tuple(_field(p, lo, hi) for p, (lo, hi) in zip(parts, _RANGES))
    dow = {0 if d == 7 else d for d in fields[4]}
    return fields[0], fields[1], fields[2], fields[3], dow, parts[2] != "*", parts[4] != "*"


def matches(expr_or_parsed, when: datetime) -> bool:
    p = parse(expr_or_parsed) if isinstance(expr_or_parsed, str) else expr_or_parsed
    minute, hour, dom, month, dow, dom_restricted, dow_restricted = p
    if when.minute not in minute or when.hour not in hour or when.month not in month:
        return False
    cron_dow = (when.weekday() + 1) % 7   # Python Monday=0 → cron Sunday=0
    if dom_restricted and dow_restricted:
        return when.day in dom or cron_dow in dow
    return when.day in dom and cron_dow in dow


def due_between(expr: str, after: datetime, until: datetime) -> bool:
    """True when the schedule fires at some whole minute in (after, until] — catches up one missed tick
    if the worker was briefly down, without replaying a backlog."""
    p = parse(expr)
    after, until = _utc(after), _utc(until)   # schedules are UTC; the DB may hand back local-zone times
    t = (after + timedelta(minutes=1)).replace(second=0, microsecond=0)
    steps = 0
    while t <= until and steps < 60 * 24:
        if matches(p, t):
            return True
        t += timedelta(minutes=1)
        steps += 1
    return False


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
