"""Plain rules behind the morning brief and alerts.

Rules first, model second: these functions decide what is worth saying, with
no AI call, so nudges stay predictable and cheap. They work on agenda items
as returned by /api/agenda (ISO `start`/`end`, `allDay`, `title`).

J's alert policy (Dec 18): new conflicts and deadlines at risk alert right
away; everything else (a free evening, tasks due today) waits for the next
morning brief.
"""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

INSTANT = "instant"
BRIEF = "brief"
ALERT_POLICY = {
    "conflict": INSTANT,
    "deadline_risk": INSTANT,
    "free_evening": BRIEF,
    "tasks_due_today": BRIEF,
}

DEADLINE_WINDOW = timedelta(hours=48)
DEFAULT_TASK_MINUTES = 60
DAY_START, DAY_END = time(8, 0), time(22, 0)
EVENING_START, EVENING_END = time(18, 0), time(22, 0)


def _parse(text: str, zone: ZoneInfo) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment.astimezone(zone) if moment.tzinfo else moment.replace(tzinfo=zone)


def timed(items: list[dict], zone: ZoneInfo) -> list[tuple[datetime, datetime, dict]]:
    """Timed events as (start, end, item), with linked copies counted once."""
    seen, result = set(), []
    for item in items:
        if item.get("kind", "event") != "event" or item.get("allDay"):
            continue
        start, end = _parse(item["start"], zone), _parse(item["end"], zone)
        key = (item.get("title", "").strip().lower(), start, end)
        if key in seen:
            continue
        seen.add(key)
        result.append((start, end, item))
    return sorted(result, key=lambda entry: entry[0])


def find_conflicts(items: list[dict], timezone: str) -> list[dict]:
    """Every pair of events that overlap."""
    zone = ZoneInfo(timezone)
    events = timed(items, zone)
    conflicts = []
    for index, (start, end, item) in enumerate(events):
        for other_start, other_end, other in events[index + 1:]:
            if other_start >= end:
                break
            if start < other_end:
                conflicts.append({"first": item, "second": other,
                                  "start": max(start, other_start).isoformat(), "end": min(end, other_end).isoformat()})
    return conflicts


def free_gaps(items: list[dict], window_start: datetime, window_end: datetime, timezone: str) -> list[tuple[datetime, datetime]]:
    zone = ZoneInfo(timezone)
    gaps, cursor = [], window_start
    for start, end, _ in timed(items, zone):
        if end <= cursor or start >= window_end:
            continue
        if start > cursor:
            gaps.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < window_end:
        gaps.append((cursor, window_end))
    return gaps


def find_block_slot(task: dict, items: list[dict], now: datetime, timezone: str) -> tuple[datetime, datetime] | None:
    """First free stretch between 8 AM and 10 PM, before the task is due."""
    zone = ZoneInfo(timezone)
    minutes = task.get("estimate_minutes") or DEFAULT_TASK_MINUTES
    needed = timedelta(minutes=minutes)
    due = _parse(task["due_at"], zone) if task.get("due_at") else now.astimezone(zone) + timedelta(days=7)
    day = now.astimezone(zone).date()
    while datetime.combine(day, DAY_START, zone) < due:
        start = max(datetime.combine(day, DAY_START, zone), now.astimezone(zone))
        end = min(datetime.combine(day, DAY_END, zone), due)
        for gap_start, gap_end in free_gaps(items, start, end, timezone):
            if gap_end - gap_start >= needed:
                return gap_start, gap_start + needed
        day += timedelta(days=1)
    return None


def deadlines_at_risk(tasks: list[dict], items: list[dict], now: datetime, timezone: str) -> list[dict]:
    """Open tasks due within 48 hours that have no time blocked for them.

    Each result carries a proposed block. Cal asks before adding it (J's rule:
    at-risk deadlines need approval; committed tasks are blocked on their own).
    """
    zone = ZoneInfo(timezone)
    risks = []
    for task in tasks:
        if task.get("status") != "open" or not task.get("due_at") or task.get("block_event_id"):
            continue
        due = _parse(task["due_at"], zone)
        if now < due <= now + DEADLINE_WINDOW:
            slot = find_block_slot(task, items, now, timezone)
            risks.append({
                "task": task,
                "due": due.isoformat(),
                "proposed_block": {"start": slot[0].isoformat(), "end": slot[1].isoformat()} if slot else None,
            })
    return risks


def free_evening(items: list[dict], day: datetime, timezone: str) -> bool:
    zone = ZoneInfo(timezone)
    start = datetime.combine(day.date(), EVENING_START, zone)
    end = datetime.combine(day.date(), EVENING_END, zone)
    return free_gaps(items, start, end, timezone) == [(start, end)]


def build_brief(items: list[dict], tasks: list[dict], now: datetime, timezone: str, name: str = "") -> dict:
    """Everything the morning brief needs for one day, with no AI involved."""
    zone = ZoneInfo(timezone)
    local = now.astimezone(zone)
    day_end = datetime.combine(local.date() + timedelta(days=1), time(0), zone)
    today_events = [entry for entry in timed(items, zone) if entry[0] < day_end and entry[1] > local.replace(hour=0, minute=0, second=0, microsecond=0)]
    upcoming = [entry for entry in today_events if entry[1] > local]
    due_today = [task for task in tasks if task.get("status") == "open" and task.get("due_at")
                 and _parse(task["due_at"], zone) < day_end]
    hour = local.hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
    next_event = upcoming[0][2] if upcoming else None
    return {
        "greeting": f"{greeting}{', ' + name if name else ''}!",
        "event_count": len(today_events),
        "next_event": next_event,
        "tasks_due_today": due_today,
        "conflicts": find_conflicts([entry[2] for entry in today_events], timezone),
        "deadlines_at_risk": deadlines_at_risk(tasks, items, now, timezone),
        "free_evening": free_evening(items, local, timezone),
    }


def brief_line(brief: dict) -> str:
    """One friendly sentence for the top of the Today screen."""
    parts = []
    count = brief["event_count"]
    parts.append("Nothing on the calendar today." if count == 0 else f"{count} event{'s' if count != 1 else ''} today.")
    if brief["next_event"]:
        start = datetime.fromisoformat(brief["next_event"]["start"])
        parts.append(f'Next up: {brief["next_event"]["title"]} at {start.strftime("%-I:%M %p")}.')
    if brief["tasks_due_today"]:
        n = len(brief["tasks_due_today"])
        parts.append(f"{n} task{'s' if n != 1 else ''} due today.")
    if brief["conflicts"]:
        parts.append("Heads up: you're double booked.")
    if brief["free_evening"]:
        parts.append("Your evening is free.")
    return " ".join(parts)
