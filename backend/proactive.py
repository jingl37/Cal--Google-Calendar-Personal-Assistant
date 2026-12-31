"""Plain rules behind the morning brief and alerts.

Rules first, model second: these functions decide what is worth saying, with
no AI call, so nudges stay predictable and cheap. They work on agenda items
as returned by /api/agenda (ISO `start`/`end`, `allDay`, `title`).

Alert policy: new conflicts and deadlines at risk alert right
away; everything else (a free evening, tasks due today) waits for the next
morning brief.
"""

from datetime import datetime, time, timedelta
from math import ceil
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
BREAK = timedelta(minutes=30)  # between two sessions of the same work
DAY_START, DAY_END = time(8, 0), time(22, 0)
EVENING_START, EVENING_END = time(18, 0), time(22, 0)


def parse(text: str, zone: ZoneInfo) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment.astimezone(zone) if moment.tzinfo else moment.replace(tzinfo=zone)


def timed(items: list[dict], zone: ZoneInfo) -> list[tuple[datetime, datetime, dict]]:
    """Timed events as (start, end, item), with linked copies counted once."""
    seen, result = set(), []
    for item in items:
        if item.get("kind", "event") != "event" or item.get("allDay"):
            continue
        start, end = parse(item["start"], zone), parse(item["end"], zone)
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


def rounded(minutes: int) -> int:
    """Up to the next quarter hour."""
    return ceil(minutes / 15) * 15


def _next_quarter(moment: datetime) -> datetime:
    late = timedelta(minutes=moment.minute % 15, seconds=moment.second, microseconds=moment.microsecond)
    return moment + timedelta(minutes=15) - late if late else moment


def work_hours(profile: dict) -> tuple[time, time]:
    """When work may be planned: 8 AM to 10 PM, outside quiet hours."""
    quiet_start, quiet_end = clock_time(profile.get("quiet_start"), time(21, 0)), clock_time(profile.get("quiet_end"), time(8, 0))
    if quiet_start <= quiet_end:  # quiet past midnight or by day: leave the usual hours
        return DAY_START, DAY_END
    first, last = max(DAY_START, quiet_end), min(DAY_END, quiet_start)
    return (first, last) if first < last else (DAY_START, DAY_END)


def _sizes(total: int, longest: int) -> list[int]:
    count = ceil(total / longest)
    size = rounded(ceil(total / count))
    return [size] * (count - 1) + [total - size * (count - 1)]


def plan_blocks(minutes: int, items: list[dict], now: datetime, until: datetime, timezone: str,
                hours: tuple[time, time] = (DAY_START, DAY_END)) -> list[dict]:
    """Free time for some work before `until`, as [{start, end}].

    Work over two hours is split into equal sessions, one a day when there is
    room. If it can't all fit, this returns as much as does.
    """
    zone, total = ZoneInfo(timezone), rounded(minutes)
    local, until = _next_quarter(now.astimezone(zone)), until.astimezone(zone)
    # A to-do set for a time ("call Grandma at 7") needs that moment free.
    busy = [*items, *({"title": item["id"], "start": item["due"], "end": (parse(item["due"], zone) + timedelta(minutes=30)).isoformat()}
                      for item in items if item.get("kind") == "task" and item.get("status") == "open" and item.get("due")
                      and parse(item["due"], zone).time().replace(second=0) != time(23, 59))]
    days, day = [], local.date()
    while datetime.combine(day, hours[0], zone) < until:
        start, end = max(datetime.combine(day, hours[0], zone), local), min(datetime.combine(day, hours[1], zone), until)
        days.append([(_next_quarter(a), b) for a, b in free_gaps(busy, start, end, timezone)] if start < end else [])
        day += timedelta(days=1)

    def place(sizes: list[int], per_day: int) -> list[tuple[datetime, datetime]] | None:
        left, found = list(sizes), []
        for gaps in days:
            today = 0
            for start, end in gaps:
                while left and today < per_day and end - start >= timedelta(minutes=left[0]):
                    stop = start + timedelta(minutes=left.pop(0))
                    found.append((start, stop))
                    start, today = stop + BREAK, today + 1
        return None if left else found

    chosen = None
    for longest, per_day in ((120, 1), (120, 2), (60, 2), (60, 4), (30, 8)):
        chosen = place(_sizes(total, longest), per_day)
        if chosen:
            break
    if not chosen:
        chosen, left = [], total
        for start, end in (gap for gaps in days for gap in gaps):
            while left >= 15:
                room = int(min((end - start).total_seconds() / 60, 120, left)) // 15 * 15
                if room < min(30, left):
                    break
                chosen.append((start, start + timedelta(minutes=room)))
                left, start = left - room, start + timedelta(minutes=room) + BREAK
    return [{"start": start.isoformat(), "end": end.isoformat()} for start, end in chosen]


def planned_minutes(blocks: list[dict]) -> int:
    return round(sum((datetime.fromisoformat(b["end"]) - datetime.fromisoformat(b["start"])).total_seconds() for b in blocks) / 60)


def length_label(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return " ".join(part for part in (f"{hours} h" if hours else "", f"{rest} min" if rest else "") if part) or "0 min"


def risk_text(risk: dict, timezone: str) -> tuple[str, str]:
    """The title and body of a deadline card."""
    title, blocks, zone = f'"{risk["task"]["title"]}" is due soon', risk["proposed_blocks"], ZoneInfo(timezone)
    if not blocks:
        return title, "No free time is left before it's due."
    times = []
    for block in blocks[:3]:
        start, end = parse(block["start"], zone).astimezone(zone), parse(block["end"], zone).astimezone(zone)
        times.append(f"{start:%a %-I:%M %p} to {end:%-I:%M %p}")
    if len(blocks) > 3:
        times.append(f"{len(blocks) - 3} more")
    listed = times[0] if len(times) == 1 else f'{", ".join(times[:-1])} and {times[-1]}'
    planned = planned_minutes(blocks)
    short = planned < risk["minutes"]
    if short:
        title = f'"{risk["task"]["title"]}" won\'t fit'
    lead = f"Only {length_label(planned)} of {length_label(risk['minutes'])} fits before it's due." if short else "No time is blocked for it yet."
    return title, f"{lead} Block {listed}?"


def deadlines_at_risk(tasks: list[dict], items: list[dict], now: datetime, timezone: str,
                      hours: tuple[time, time] = (DAY_START, DAY_END)) -> list[dict]:
    """Work due within 48 hours that has no time blocked for it.

    Only to-dos the person committed to or gave a length count: "buy milk"
    needs a reminder, not a block. Each result carries proposed blocks, and
    Cal asks before adding them.
    """
    zone = ZoneInfo(timezone)
    risks = []
    for task in tasks:
        if (task.get("status") != "open" or not task.get("due_at") or task.get("block_event_id")
                or not (task.get("committed") or task.get("estimate_minutes"))):
            continue
        due = parse(task["due_at"], zone)
        if now < due <= now + DEADLINE_WINDOW:
            minutes = task.get("estimate_minutes") or DEFAULT_TASK_MINUTES
            risks.append({"task": task, "minutes": minutes,
                          "proposed_blocks": plan_blocks(minutes, items, now, due, timezone, hours)})
    return risks


def free_evening(items: list[dict], day: datetime, timezone: str) -> bool:
    zone = ZoneInfo(timezone)
    start = datetime.combine(day.date(), EVENING_START, zone)
    end = datetime.combine(day.date(), EVENING_END, zone)
    return free_gaps(items, start, end, timezone) == [(start, end)]


def build_brief(items: list[dict], tasks: list[dict], now: datetime, timezone: str, name: str = "",
                hours: tuple[time, time] = (DAY_START, DAY_END)) -> dict:
    """Everything the morning brief needs for one day, with no AI involved."""
    zone = ZoneInfo(timezone)
    local = now.astimezone(zone)
    day_end = datetime.combine(local.date() + timedelta(days=1), time(0), zone)
    today_events = [entry for entry in timed(items, zone) if entry[0] < day_end and entry[1] > local.replace(hour=0, minute=0, second=0, microsecond=0)]
    upcoming = [entry for entry in today_events if entry[1] > local]
    due_today = [task for task in tasks if task.get("status") == "open" and task.get("due_at")
                 and parse(task["due_at"], zone) < day_end]
    hour = local.hour
    greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
    # Stored times are in UTC; the brief speaks in local time.
    next_event = {**upcoming[0][2], "start": upcoming[0][0].isoformat()} if upcoming else None
    return {
        "greeting": f"{greeting}{', ' + name if name else ''}!",
        "event_count": len(today_events),
        "next_event": next_event,
        "tasks_due_today": due_today,
        "conflicts": find_conflicts([entry[2] for entry in today_events], timezone),
        "deadlines_at_risk": deadlines_at_risk(tasks, items, now, timezone, hours),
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


# ---------------------------------------------------------------------------
# Dado's moment: what the mascot on Home is doing right now
# ---------------------------------------------------------------------------

# Poses match the Dado sprite sheets in the app (apps/mobile/src/components/dado).
READY_BEFORE = timedelta(minutes=15)
LEAVE_BEFORE = timedelta(minutes=10)
WIND_DOWN = timedelta(hours=1)
NEW_DAY = timedelta(hours=2)


def clock_time(text: str | None, fallback: time) -> time:
    if not text:
        return fallback
    hours, minutes = str(text).split(":")[:2]
    return time(int(hours), int(minutes))


def in_quiet_hours(local: datetime, quiet_start: time, quiet_end: time) -> bool:
    now = local.time()
    if quiet_start <= quiet_end:
        return quiet_start <= now < quiet_end
    return now >= quiet_start or now < quiet_end


def quiet_now(profile: dict, now: datetime, timezone: str) -> bool:
    return in_quiet_hours(now.astimezone(ZoneInfo(timezone)), clock_time(profile.get("quiet_start"), time(21, 0)),
                          clock_time(profile.get("quiet_end"), time(8, 0)))


def clock_label(moment: datetime) -> str:
    return moment.strftime("%-I:%M")


def dado_moment(items: list[dict], tasks: list[dict], now: datetime, timezone: str, name: str = "",
                quiet_start: str | None = None, quiet_end: str | None = None) -> dict:
    """Pick Dado's pose and line for Home, by plain rules (first match wins).

    Quiet hours: asleep. The hour before: drowsy. A double booking today:
    clash. In an event: focus (keeps quiet). Leaving for an event with a
    place: run. An event within 15 minutes: ready. Every to-do done: happy.
    The first two hours of the day: newday. Otherwise idle, watching you.
    """
    zone = ZoneInfo(timezone)
    local = now.astimezone(zone)
    start_quiet, end_quiet = clock_time(quiet_start, time(21, 0)), clock_time(quiet_end, time(8, 0))
    day_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    events = [entry for entry in timed(items, zone) if entry[0] < day_end and entry[1] > day_start]
    current = next((entry for entry in events if entry[0] <= local < entry[1]), None)
    upcoming = next((entry for entry in events if entry[0] > local), None)
    later = [entry for entry in events if entry[1] > local]
    clashes = find_conflicts([entry[2] for entry in later], timezone)
    today_tasks = [task for task in tasks if task.get("due_at") and day_start <= parse(task["due_at"], zone) < day_end
                   and task.get("status") in ("open", "done")]
    done = sum(1 for task in today_tasks if task.get("status") == "done")
    left = len(today_tasks) - done
    first = name.split(" ")[0] if name else ""

    def moment(mood: str | None, line: str) -> dict:
        return {"mood": mood, "line": line}

    if in_quiet_hours(local, start_quiet, end_quiet):
        result = moment("sleep", "Zzz")
    elif in_quiet_hours(local + WIND_DOWN, start_quiet, end_quiet):
        result = moment("drowsy", "Getting sleepy")
    elif clashes:
        result = moment("clash", "You're double booked!")
    elif current:
        result = moment("focus", f"Shh, {current[2]['title']}")
    elif upcoming and upcoming[2].get("location") and upcoming[0] - local <= LEAVE_BEFORE:
        result = moment("run", "Time to go!")
    elif upcoming and upcoming[0] - local <= READY_BEFORE:
        result = moment("ready", "Almost time!")
    elif today_tasks and left == 0:
        result = moment("happy", "You did it!")
    elif local - datetime.combine(local.date(), end_quiet, zone) < NEW_DAY and local.time() >= end_quiet:
        result = moment("newday", f"Morning, {first}!" if first else "Morning!")
    else:
        result = moment(None, "Tap me to talk")

    nxt = current or upcoming
    return {
        **result,
        "todo": {"done": done, "total": len(today_tasks), "left": left},
        "next_event": {"title": nxt[2]["title"], "start": nxt[0].isoformat(), "now": nxt is current,
                       "label": f'{nxt[2]["title"]} at {clock_label(nxt[0])}' if nxt is not current else f'{nxt[2]["title"]} now'}
        if nxt else None,
    }
