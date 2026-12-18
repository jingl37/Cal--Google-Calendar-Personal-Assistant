"""Checks the agent runs before it writes: conflicts, travel gaps, preferences."""

import json
from contextvars import ContextVar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from calendar_assist import (
    create_new_calendar_event,
    delete_calendar_event,
    get_calendar_event,
    get_calendar_free_slot,
    is_calendar_slot_free,
    list_events_in_window,
    update_calendar_event,
)

# Remembered facts for the user behind the current request. Calendar tools run
# deep inside the agent's tool loop, so a context variable is how they reach them.
USER_FACTS: ContextVar[tuple] = ContextVar("user_profile_facts", default=())


def set_user_facts(facts) -> None:
    USER_FACTS.set(tuple(facts or ()))


def calendar_events(start: datetime, end: datetime):
    """Read events across every account and visible calendar."""
    try:
        return list_events_in_window(start.isoformat(), end.isoformat())
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Calendar Error: {exc}") from exc


def _aware(text: str, timezone: str) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=ZoneInfo(timezone))


def calendar_conflicts(start_text, end_text, timezone, location="", exclude_event_id=None, events=None):
    """Find overlaps and short transitions for a proposed calendar time.

    Callers that test several candidate times can pass a pre-fetched event
    list covering all of them, which avoids re-querying every calendar.
    """
    start, end = _aware(start_text, timezone), _aware(end_text, timezone)
    if events is None:
        events = calendar_events(start - timedelta(minutes=15), end + timedelta(minutes=15))
    overlaps, transitions = [], []
    seen = set()
    for event in events:
        if event.get("id") == exclude_event_id:
            continue
        event_start = event.get("start", {}).get("dateTime")
        event_end = event.get("end", {}).get("dateTime")
        if not event_start or not event_end:
            continue
        event_start, event_end = datetime.fromisoformat(event_start), datetime.fromisoformat(event_end)
        title, event_location = event.get("summary", "Another event"), event.get("location", "")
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


def preference_warnings(start_text, end_text):
    """Apply simple guardrails based on the user facts Cal has learned."""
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


def suggest_open_times(start_text, end_text, timezone):
    """Offer nearby same-day alternatives with the same duration."""
    start, end = _aware(start_text, timezone), _aware(end_text, timezone)
    duration = end - start
    offsets = (0.5, 1, 1.5, 2, -0.5, -1)
    # One fetch spanning every candidate. Querying per candidate would hit each
    # of the user's calendars six times over.
    events = calendar_events(start + timedelta(hours=min(offsets)) - timedelta(minutes=15),
                             start + timedelta(hours=max(offsets)) + duration + timedelta(minutes=15))
    suggestions = []
    for offset in offsets:
        candidate = start + timedelta(hours=offset)
        candidate_end = candidate + duration
        if candidate.hour < 7 or candidate_end.hour > 22:
            continue
        if not calendar_conflicts(candidate.isoformat(), candidate_end.isoformat(), timezone, events=events)[0]:
            suggestions.append(candidate.strftime("%A at %-I:%M %p"))
    return suggestions[:2]


def safe_create_calendar_event(summary: str, start_time: str, end_time: str, time_zone: str, description: str = None, location: str = None, confirmed: bool = False):
    """Create an event only when it passes conflict and preference checks."""
    overlaps, transitions = calendar_conflicts(start_time, end_time, time_zone, location or "")
    warnings = preference_warnings(start_time, end_time)
    if overlaps and not confirmed:
        alternatives = suggest_open_times(start_time, end_time, time_zone)
        return json.dumps({"needs_confirmation": True, "reason": f"Overlaps with {', '.join(overlaps)}.", "alternatives": alternatives, "message": "Explain the overlap, offer the alternatives, and ask: 'Would you like me to add it anyway?' Do not create the event yet."})
    if (transitions or warnings) and not confirmed:
        return json.dumps({"needs_confirmation": True, "reason": " ".join(transitions + warnings), "message": "Explain this warning, offer any sensible alternative, and ask: 'Would you like me to keep this time anyway?' Do not create the event yet."})
    return create_new_calendar_event(summary, start_time, end_time, time_zone, description, location)


# Expose the guarded create function, rather than the raw create function, to Cal.
calendar_tools = [safe_create_calendar_event, delete_calendar_event, get_calendar_event, update_calendar_event, is_calendar_slot_free, get_calendar_free_slot]
