"""Checks made before a write: conflicts, travel gaps, preferences.

They work on agenda items (see routes/events.py), so Google, Lately-only and
Apple events all count.
"""

from contextvars import ContextVar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# Remembered facts for the user behind the current request. Calendar tools run
# deep inside the agent's tool loop, so a context variable is how they reach them.
USER_FACTS: ContextVar[tuple] = ContextVar("user_profile_facts", default=())


def set_user_facts(facts) -> None:
    USER_FACTS.set(tuple(facts or ()))


# How far around a proposed time the checks need to look: the alternatives
# reach two hours later and one hour earlier.
LOOK_BEFORE, LOOK_AFTER = timedelta(hours=1, minutes=15), timedelta(hours=2, minutes=15)


def _aware(text: str, timezone: str) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=ZoneInfo(timezone))


def check_window(start_text: str, end_text: str, timezone: str) -> tuple[datetime, datetime]:
    return _aware(start_text, timezone) - LOOK_BEFORE, _aware(end_text, timezone) + LOOK_AFTER


def calendar_conflicts(start_text, end_text, timezone, items, location="", exclude_event_id=None):
    """Find overlaps and short transitions for a proposed calendar time."""
    zone = ZoneInfo(timezone)
    start, end = _aware(start_text, timezone), _aware(end_text, timezone)
    overlaps, transitions = [], []
    seen = set()
    for item in items:
        if item.get("kind", "event") != "event" or item.get("allDay") or item["id"] == exclude_event_id:
            continue
        event_start, event_end = _aware(item["start"], timezone).astimezone(zone), _aware(item["end"], timezone).astimezone(zone)
        title, event_location = item["title"], item.get("location", "")
        # One event copied onto two calendars is still one clash.
        key = (title, event_start, event_end)
        if key in seen:
            continue
        seen.add(key)
        if start < event_end and end > event_start:
            overlaps.append(f"{title} ({event_start.strftime('%-I:%M %p')}–{event_end.strftime('%-I:%M %p')})")
        else:
            gap = (start - event_end).total_seconds() / 60 if event_end <= start else (event_start - end).total_seconds() / 60
            if 0 <= gap < 15 and location and event_location and location.lower() != event_location.lower():
                transitions.append(f"Only {int(gap)} minutes between this and {title} at {event_location}.")
    return overlaps, transitions


def todo_clashes(start_text, end_text, timezone, items):
    """To-dos set for a time inside the proposed event ("call Grandma at 7").

    One due at 11:59 PM just means "that day", and one with time already
    blocked is on the calendar, so neither counts.
    """
    zone = ZoneInfo(timezone)
    start, end = _aware(start_text, timezone), _aware(end_text, timezone)
    found = []
    for item in items:
        if item.get("kind") != "task" or item.get("status") != "open" or item.get("blocked") or not item.get("due"):
            continue
        due = _aware(item["due"], timezone).astimezone(zone)
        if start <= due < end and (due.hour, due.minute) != (23, 59):
            found.append(f'Your to-do "{item["title"]}" is set for {due.strftime("%-I:%M %p")}.')
    return found


def preference_warnings(start_text, end_text):
    """Apply simple guardrails based on the user facts Lately has learned."""
    # Facts come from the per-request context variable, so one user's
    # preferences can never leak into another user's calendar checks.
    facts = " ".join(USER_FACTS.get()).lower()
    start, end = datetime.fromisoformat(start_text), datetime.fromisoformat(end_text)
    warnings = []
    if any(phrase in facts for phrase in ("avoid early", "not a morning", "hate mornings")) and start.hour < 9:
        warnings.append("This is before 9 AM, and you previously said you prefer to avoid early mornings.")
    if (end - start) > timedelta(hours=3):
        warnings.append("This is longer than three hours; consider adding a break.")
    return warnings


def suggest_open_times(start_text, end_text, timezone, items):
    """Offer nearby same-day alternatives with the same duration."""
    start, end = _aware(start_text, timezone).astimezone(ZoneInfo(timezone)), _aware(end_text, timezone)
    duration = end - start
    suggestions = []
    for offset in (0.5, 1, 1.5, 2, -0.5, -1):
        candidate = start + timedelta(hours=offset)
        candidate_end = candidate + duration
        if candidate.hour < 7 or candidate_end.hour > 22:
            continue
        if not calendar_conflicts(candidate.isoformat(), candidate_end.isoformat(), timezone, items)[0]:
            suggestions.append(candidate.strftime("%A at %-I:%M %p"))
    return suggestions[:2]
