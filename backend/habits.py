"""Habits Dado notices in the calendar, such as "Gym on Tuesdays, around 6 PM".

They are worked out from the last weeks of events by plain rules, with no AI
call and nothing extra stored, so a habit fades by itself once it stops. Only
"forget this" is kept (in the action log, with Undo), so a forgotten habit
never comes back on its own.
"""

import hashlib
import logging
import re
import time as clock
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import median
from zoneinfo import ZoneInfo

import proactive
import store
from routes.events import agenda_items
from supabase_store import AuthUser, rest

log = logging.getLogger("cal.habits")

LOOK_BACK = timedelta(days=54)  # what the synced store can answer
RECENT = timedelta(days=21)
MIN_TIMES = 3  # on the same weekday
MIN_SHARE = 0.6  # of the weeks since it started
MIN_LOOSE = 6  # for something done often, on no fixed day
CLOSE = 75  # minutes around the usual start
MOST = 12
REMEMBER = 3600  # seconds a chat may reuse the last look

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# Appointments that are nobody's business, not even as a helpful note.
PRIVATE = re.compile(r"\b(therap\w*|counsell?\w*|psych\w*|doctor|dr|clinic|hospital|medical|chemo|dialysis|rehab|aa|na|court (?:date|hearing)|lawyer|"
                     r"probation|parole|fertility|ivf|ob ?gyn|confession|support group)\b", re.I)
_cache: dict[tuple[str, str], tuple[float, list[dict]]] = {}


def activity(title: str) -> str:
    """The name shared by "Gym w/ Alex", "gym 💪" and "Gym (2)"."""
    text = re.sub(r"\(.*?\)|\b(with|w/|@)\s.*$", " ", title.lower())
    return " ".join(re.sub(r"[^\w\s'&-]|\d", " ", text).split())[:60]


def habit_id(name: str) -> str:
    return "habit-" + hashlib.sha256(name.encode()).hexdigest()[:16]


def _joined(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f'{", ".join(words[:-1])} and {words[-1]}'


def _days_text(days: list[int]) -> str:
    if len(days) == 7:
        return "every day"
    if days == [0, 1, 2, 3, 4]:
        return "on weekdays"
    if days == [5, 6]:
        return "on weekends"
    return "on " + _joined([f"{DAYS[d]}s" for d in days])


def _usual_start(starts: list[datetime]) -> tuple[int | None, str]:
    """The usual start in minutes after midnight, and how to say it."""
    minutes = [s.hour * 60 + s.minute for s in starts]
    middle = median(minutes)
    if sum(abs(m - middle) <= CLOSE for m in minutes) >= 0.7 * len(minutes):
        near = round(middle / 30) * 30 % (24 * 60)
        label = datetime(2000, 1, 1, near // 60, near % 60).strftime("%-I:%M %p").replace(":00", "")
        return near, f", around {label}"
    for part, low, high in (("in the morning", 4, 12), ("in the afternoon", 12, 17), ("in the evening", 17, 24)):
        if sum(low * 60 <= m < high * 60 for m in minutes) >= 0.7 * len(minutes):
            return None, f", usually {part}"
    return None, ""


def find_habits(items: list[dict], now: datetime, timezone: str) -> list[dict]:
    """Things the person keeps choosing to do, strongest first.

    Repeating events, imported classes and blocked work are already planned,
    so they aren't habits. Neither is anything from a calendar they only read.
    """
    zone = ZoneInfo(timezone)
    groups: dict[str, dict] = defaultdict(dict)
    for start, end, item in proactive.timed(items, zone):
        source = item.get("source") or {}
        if (end > now or item.get("repeats") or item.get("origin") in ("block", "schedule", "syllabus")
                or (source.get("type") == "google" and not source.get("writable")) or PRIVATE.search(item["title"])):
            continue
        name = activity(item["title"])
        if len(name) > 1:
            groups[name].setdefault(start.date(), (start, end, item["title"]))  # once a day is enough

    today, found = now.astimezone(zone).date(), []
    for name, by_day in groups.items():
        dates = sorted(by_day)
        if now.astimezone(zone).date() - dates[-1] > RECENT:
            continue
        days = []
        for weekday in range(7):
            on = [d for d in dates if d.weekday() == weekday]
            if len(on) < MIN_TIMES or today - on[-1] > RECENT:
                continue
            # Weeks since it began, up to the last time that weekday came around.
            weeks = ((today - timedelta(days=(today.weekday() - weekday) % 7)) - on[0]).days // 7 + 1
            if len(on) / weeks >= MIN_SHARE:
                days.append(weekday)
        used = [by_day[d] for d in dates if not days or d.weekday() in days]
        near, when = _usual_start([start for start, _, _ in used])
        if days:
            text = _days_text(days)
        else:
            weeks = max(((today - dates[0]).days + 1) / 7, 1)
            often = round(len(dates) / weeks)
            if len(dates) < MIN_LOOSE or weeks < 3 or often < 1:
                continue
            text = "about once a week" if often == 1 else f"about {often} times a week"
        label = name[:1].upper() + name[1:]
        found.append({
            "id": habit_id(name), "name": name, "text": f"{label} {text}{when}", "times": len(used), "days": days, "start": near,
            "minutes": max(15, round(median((end - start).total_seconds() / 60 for start, end, _ in used) / 15) * 15),
        })
    return sorted(found, key=lambda h: -h["times"])[:MOST]


def usual_times(habits: list[dict], now: datetime, until: datetime, timezone: str) -> list[dict]:
    """Coming slots that usually go to a habit, shaped like events, so planned work can leave them free."""
    zone = ZoneInfo(timezone)
    day, last, slots = now.astimezone(zone).date(), until.astimezone(zone).date(), []
    while day <= last:
        for habit in habits:
            if day.weekday() in habit["days"] and habit["start"] is not None:
                start = datetime(day.year, day.month, day.day, habit["start"] // 60, habit["start"] % 60, tzinfo=zone)
                slots.append({"id": f'{habit["id"]}:{day}', "kind": "event", "title": habit["name"], "start": start.isoformat(),
                              "end": (start + timedelta(minutes=habit["minutes"])).isoformat()})
        day += timedelta(days=1)
    return slots


async def _forgotten(user: AuthUser) -> set[str]:
    rows = await rest(user, "GET", "action_log", params={
        "user_id": f"eq.{user.id}", "target_type": "eq.habit", "undone_at": "is.null", "select": "target_id"}) or []
    return {row["target_id"] for row in rows}


async def habits_of(user: AuthUser, timezone: str, fresh: bool = False) -> list[dict]:
    """This person's habits, without the ones they asked Dado to forget."""
    kept = _cache.get((user.id, timezone))
    if kept and not fresh and clock.time() - kept[0] < REMEMBER:
        found = kept[1]
    else:
        now = datetime.now(ZoneInfo(timezone))
        found = find_habits(await agenda_items(user, now - LOOK_BACK, now, timezone, include_tasks=False), now, timezone)
        if len(_cache) > 1000:
            _cache.clear()
        _cache[(user.id, timezone)] = (clock.time(), found)
    gone = await _forgotten(user) if found else set()
    return [habit for habit in found if habit["id"] not in gone]


async def habits_or_none(user: AuthUser, timezone: str) -> list[dict]:
    """For places where habits only help: trouble finding them never gets in the way."""
    try:
        return await habits_of(user, timezone)
    except Exception:
        log.exception("Couldn't look for habits")
        return []


async def forget(user: AuthUser, habit: dict) -> dict:
    # Only a hash of its name is kept, which is enough to stay forgotten.
    return await store.log_action(user, "user", "delete", "habit", habit["id"], "Forgot a habit")
