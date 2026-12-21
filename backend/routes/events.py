"""Agenda reads and event writes across Google and Cal's own calendar."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from googleapiclient.errors import HttpError
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import store
from accounts import ensure_cal_calendar, list_calendars
from calendar_assist import ACTION_SINK, CURRENT_ACCOUNTS, DEFAULT_TARGET, WriteTarget, get_event, insert_event, remove_event, replace_event
from config import DEFAULT_TIMEZONE
from deps import any_calendar_user, calendar_user
from guardrails import calendar_conflicts, calendar_events, preference_warnings, set_user_facts, suggest_open_times
from routes.common import day_window, google_item, store_item, task_item, zone_for
from supabase_store import AuthUser, get_profile

router = APIRouter()
CAL_ACCOUNT = "cal"


class EventInput(BaseModel):
    title: str
    start: str
    end: str
    location: str = ""
    description: str = ""


class NewEventInput(EventInput):
    # "default" (the calendar picked at setup), "cal" (Cal only) or a calendars.id.
    calendar: str = "default"
    timezone: str = DEFAULT_TIMEZONE
    all_day: bool = False
    # Skip the overlap check after the user has said "add it anyway".
    confirmed: bool = False


async def load_user_facts(user: AuthUser) -> dict:
    """Expose the signed-in user's remembered facts to the calendar guardrails."""
    profile = await get_profile(user)
    set_user_facts(profile.get("facts"))
    return profile


async def agenda_items(user: AuthUser, start: datetime, end: datetime, timezone: str, include_tasks: bool = True) -> list[dict]:
    """Every event and task in a window, from every source, in one list."""
    items: list[dict] = []
    if CURRENT_ACCOUNTS.get():
        raw = await run_in_threadpool(calendar_events, start, end)
        items.extend(google_item(event, timezone) for event in raw)
    calendars = await list_calendars(user)
    visible_cal = [c for c in calendars if c.get("account_id") is None and c.get("visible", True)]
    colors = {c["id"]: c.get("color") for c in calendars}
    rows = await store.list_store_events(user, start.isoformat(), end.isoformat(), [c["id"] for c in visible_cal])
    # Store rows that mirror a Google event stay hidden: the Google copy is shown.
    items.extend(store_item(row, colors.get(row["calendar_id"], "#7C6CF2")) for row in rows if not row.get("external_id"))
    if include_tasks:
        for task in await store.list_tasks(user, status=None, due_before=end.isoformat()):
            if task.get("due_at") and task["due_at"] >= start.isoformat():
                items.append(task_item(task))
    return sorted(items, key=lambda item: (item.get("start") or item.get("due") or ""))


@router.get("/api/agenda")
async def get_agenda(
    date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    days: int = Query(1, ge=1, le=42),
    timezone: str = DEFAULT_TIMEZONE,
    user: AuthUser = Depends(any_calendar_user),
):
    start, end = day_window(date, days, timezone)
    items = await agenda_items(user, start, end, timezone)
    undated = [task_item(t) for t in await store.list_tasks(user, status="open") if not t.get("due_at")]
    return {"date": date, "days": days, "items": items, "undated_tasks": undated,
            "google_connected": bool(CURRENT_ACCOUNTS.get())}


# --- Legacy day view used by the current web app ---------------------------

def build_suggestions(events, day: datetime):
    """Create useful Ask Cal prompts from the selected day's schedule."""
    dated_events = [event for event in events if not event.get("allDay")]
    suggestions = []
    if dated_events:
        suggestions.append(f"Review my {len(dated_events)} event{'s' if len(dated_events) != 1 else ''} for {day.strftime('%A')}")
        suggestions.append(f"Help me prepare for {dated_events[0]['title']}")
    else:
        suggestions.append(f"Help me plan {day.strftime('%A')}")
        suggestions.append("Find time for a workout this week")
    suggestions.append("What is one thing I should prioritize this week?")
    return suggestions[:3]


def legacy_event(item: dict) -> dict:
    return {
        "id": item["id"],
        "calendarId": item["source"].get("calendarId", "primary"),
        "accountId": item["source"].get("accountId") or CAL_ACCOUNT,
        "title": item["title"], "description": item["description"], "location": item["location"],
        "start": item["start"], "end": item["end"], "allDay": item["allDay"], "timezone": item["timezone"],
    }


@router.get("/api/calendar")
async def get_calendar(
    date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    timezone: str = DEFAULT_TIMEZONE,
    user: AuthUser = Depends(calendar_user),
):
    start, end = day_window(date, 1, timezone)
    items = await agenda_items(user, start, end, timezone, include_tasks=False)
    events = [legacy_event(item) for item in items]
    return {"date": date, "events": events, "suggestions": build_suggestions(events, start)}


# --- Writes ------------------------------------------------------------------

async def _flush(user: AuthUser, actor: str = "user") -> list[str]:
    return [entry["id"] for entry in await store.flush_recorded_actions(user, ACTION_SINK.get(), actor)]


def _check_time(input_data: EventInput, timezone: str, exclude_id: str | None = None):
    """Raise 409 with alternatives when the time clashes or breaks a preference."""
    overlaps, transitions = calendar_conflicts(input_data.start, input_data.end, timezone, input_data.location, exclude_id)
    warnings = preference_warnings(input_data.start, input_data.end)
    if overlaps or transitions or warnings:
        alternatives = suggest_open_times(input_data.start, input_data.end, timezone) if overlaps else []
        raise HTTPException(status_code=409, detail={
            "reason": " ".join(([f"Overlaps with {', '.join(overlaps)}."] if overlaps else []) + transitions + warnings),
            "alternatives": alternatives,
        })


def _google_body(input_data: NewEventInput | EventInput, timezone: str, all_day: bool = False) -> dict:
    body = {"summary": input_data.title, "location": input_data.location, "description": input_data.description}
    if all_day:
        body.update({"start": {"date": input_data.start[:10]}, "end": {"date": input_data.end[:10]}})
    else:
        body.update({"start": {"dateTime": input_data.start, "timeZone": timezone},
                     "end": {"dateTime": input_data.end, "timeZone": timezone}})
    return body


async def create_event_everywhere(user: AuthUser, input_data: NewEventInput, origin: str = "manual",
                                  origin_note: str = "", actor: str = "user") -> dict:
    """Save a new event in Cal and copy it to the user's default calendar.

    J's rule (Dec 17): new events live in Cal and on the default Google or
    Apple calendar. With no Google account yet, the event stays in Cal only.
    One action log entry covers both copies, so Undo removes both.
    """
    cal_calendar = await ensure_cal_calendar(user)
    target = None
    if input_data.calendar not in ("default", CAL_ACCOUNT):
        chosen = next((c for c in await list_calendars(user) if c["id"] == input_data.calendar), None)
        if not chosen:
            raise HTTPException(status_code=404, detail="That calendar isn't connected.")
        if chosen.get("account_id") is None:
            target = None
        elif not chosen.get("writable"):
            raise HTTPException(status_code=403, detail=f'{chosen["name"]} is read-only, so Cal can\'t add events there.')
        else:
            target = WriteTarget(chosen["account_id"], chosen["external_id"])
    elif input_data.calendar == "default" and CURRENT_ACCOUNTS.get():
        target = DEFAULT_TARGET.get()

    google_copy = None
    if target:
        body = _google_body(input_data, input_data.timezone, input_data.all_day)
        try:
            google_copy = await run_in_threadpool(insert_event, body, target)
        except HttpError as exc:
            raise HTTPException(status_code=502, detail=f"Google didn't save the event: {exc.reason}") from exc
        ACTION_SINK.set(None)  # covered by the Cal entry below

    row, action = await store.create_store_event(user, {
        "calendar_id": cal_calendar["id"],
        "title": input_data.title,
        "description": input_data.description,
        "location": input_data.location,
        "starts_at": input_data.start if not input_data.all_day else f"{input_data.start[:10]}T00:00:00Z",
        "ends_at": input_data.end if not input_data.all_day else f"{input_data.end[:10]}T00:00:00Z",
        "all_day": input_data.all_day,
        "timezone": input_data.timezone,
        "origin": origin,
        "origin_note": origin_note,
    }, actor=actor)
    if google_copy:
        ref = {"account_id": target.account_id, "calendar_id": target.calendar_id, "event_id": google_copy["id"]}
        await store.link_google_copy(user, row["id"], action["id"], google_copy["id"], ref)
        item = google_item({**google_copy, "accessRole": "owner"}, input_data.timezone)
    else:
        item = store_item(row, cal_calendar.get("color", "#7C6CF2"))
    return {"item": item, "event_id": row["id"], "action_id": action["id"]}


@router.post("/api/events")
async def create_event(input_data: NewEventInput, user: AuthUser = Depends(any_calendar_user)):
    zone_for(input_data.timezone)
    await load_user_facts(user)
    if not input_data.confirmed and not input_data.all_day and CURRENT_ACCOUNTS.get():
        await run_in_threadpool(_check_time, input_data, input_data.timezone)
    return await create_event_everywhere(user, input_data)


@router.put("/api/events/{event_id}")
async def update_event(event_id: str, input_data: EventInput, timezone: str = DEFAULT_TIMEZONE,
                       calendar_id: str = "primary", account_id: str | None = None,
                       user: AuthUser = Depends(any_calendar_user)):
    """Update one event from the timeline editor, after the usual checks."""
    zone_for(timezone)
    await load_user_facts(user)
    if account_id == CAL_ACCOUNT:
        row, action = await store.update_store_event(user, event_id, {
            "title": input_data.title, "location": input_data.location, "description": input_data.description,
            "starts_at": input_data.start, "ends_at": input_data.end,
        })
        return {**store_item(row), "action_id": action["id"]}

    if not CURRENT_ACCOUNTS.get():
        raise HTTPException(status_code=409, detail="Connect Google Calendar to continue.")

    def apply():
        _check_time(input_data, timezone, event_id)
        event = get_event(account_id or DEFAULT_TARGET.get().account_id, calendar_id, event_id)
        return replace_event(event, _google_body(input_data, timezone))

    try:
        saved = await run_in_threadpool(apply)
    except HTTPException:
        raise
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Calendar update failed: {exc}") from exc
    action_ids = await _flush(user)
    item = google_item({**saved, "accessRole": "owner"}, timezone)
    # The web app reads the legacy flat shape; the iPhone app reads `item`.
    return {**legacy_event(item), "item": item, "action_id": action_ids[0] if action_ids else None}


@router.delete("/api/events/{event_id}")
async def delete_event(event_id: str, calendar_id: str = "primary", account_id: str | None = None,
                       user: AuthUser = Depends(any_calendar_user)):
    if account_id == CAL_ACCOUNT:
        action = await store.delete_store_event(user, event_id)
        return {"message": "Event deleted.", "action_id": action["id"]}
    if not CURRENT_ACCOUNTS.get():
        raise HTTPException(status_code=409, detail="Connect Google Calendar to continue.")

    def apply():
        remove_event(get_event(account_id or DEFAULT_TARGET.get().account_id, calendar_id, event_id))

    try:
        await run_in_threadpool(apply)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Calendar deletion failed: {exc}") from exc
    action_ids = await _flush(user)
    return {"message": "Event deleted.", "action_id": action_ids[0] if action_ids else None}
