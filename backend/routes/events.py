"""Agenda reads and event writes across Google and Lately's own calendar."""

from datetime import datetime, timedelta
from datetime import timezone as utc

from fastapi import APIRouter, Depends, HTTPException, Query
from googleapiclient.errors import HttpError
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import store
import sync
from accounts import ensure_cal_calendar, list_accounts, list_calendars
from calendar_assist import ACTION_SINK, CURRENT_ACCOUNTS, DEFAULT_TARGET, WriteTarget, get_event, insert_event, list_events_in_window, remove_event, replace_event
from config import DEFAULT_TIMEZONE
from deps import any_calendar_user, calendar_user
from guardrails import calendar_conflicts, check_window, preference_warnings, set_user_facts, suggest_open_times, todo_clashes
from routes.common import day_window, google_item, store_item, task_item, zone_for
from supabase_store import AuthUser, get_profile

router = APIRouter()
CAL_ACCOUNT = "cal"


class EventInput(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    start: str
    end: str
    location: str = ""
    description: str = ""
    all_day: bool = False


class NewEventInput(EventInput):
    # "default" (the calendar picked at setup), "cal" (Lately only) or a calendars.id.
    calendar: str = "default"
    timezone: str = DEFAULT_TIMEZONE
    # RFC 5545 rules, such as ["RRULE:FREQ=WEEKLY;BYDAY=MO"].
    recurrence: list[str] | None = None
    # Skip the overlap check after the user has said "add it anyway".
    confirmed: bool = False


def calendar_events(start: datetime, end: datetime, skip: frozenset = frozenset()) -> list[dict]:
    """Read Google events live, across every account and visible calendar not in `skip`."""
    try:
        return list_events_in_window(start.isoformat(), end.isoformat(), skip=skip)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Calendar Error: {exc}") from exc


async def load_user_facts(user: AuthUser) -> dict:
    """Expose the signed-in user's remembered facts to the calendar guardrails."""
    profile = await get_profile(user)
    set_user_facts(profile.get("facts"))
    return profile


def _in_window(row: dict, start: datetime, end: datetime) -> bool:
    """All-day events belong to dates, so compare them in the reader's own days."""
    if not row.get("all_day"):
        return True
    last_day = (end - timedelta(microseconds=1)).date().isoformat()
    return row["starts_at"][:10] <= last_day and row["ends_at"][:10] > start.date().isoformat()


async def agenda_items(user: AuthUser, start: datetime, end: datetime, timezone: str, include_tasks: bool = True) -> list[dict]:
    """Every event and task in a window, from every source, in one list.

    Synced calendars are read from Lately's store. A Google calendar that hasn't
    synced yet, or a date outside the synced window, is read live.
    """
    await sync.sync_all(user)
    calendars = [c for c in await list_calendars(user) if c.get("visible", True)]
    accounts = {a["id"]: a for a in await list_accounts(user)}
    connected = {a.id for a in CURRENT_ACCOUNTS.get()}
    serves = sync.serves(start, end)

    def stored(calendar: dict) -> bool:
        account = accounts.get(calendar.get("account_id"))
        if not account or account["provider"] != "google":
            return True
        # Also when Google needs a new sign-in: the last known events beat an empty day.
        return serves and sync.is_synced(calendar)

    kept = {c["id"]: c for c in calendars if stored(c)}
    items: list[dict] = []
    if connected:
        skip = frozenset((c["account_id"], c["external_id"]) for c in kept.values() if c.get("account_id"))
        raw = await run_in_threadpool(calendar_events, start, end, skip)
        items.extend(google_item(event, timezone) for event in raw)
    for row in await store.list_store_events(user, start.isoformat(), end.isoformat(), list(kept)):
        calendar = kept[row["calendar_id"]]
        account = accounts.get(calendar.get("account_id"))
        # Older rows in Lately's calendar that mirror a Google event: the Google copy is shown.
        if (not account and row.get("external_id")) or not _in_window(row, start, end):
            continue
        items.append(store_item(row, calendar.get("color") or "#7C6CF2", calendar, account))
    if include_tasks:
        for task in await store.list_tasks(user, status=None, due_before=end.isoformat()):
            if task.get("due_at") and datetime.fromisoformat(task["due_at"]) >= start:
                items.append(task_item(task))

    def when(item: dict) -> datetime:
        moment = datetime.fromisoformat(item.get("start") or item["due"])
        return moment if moment.tzinfo else moment.replace(tzinfo=start.tzinfo)
    return sorted(items, key=when)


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
    """Create useful Ask Lately prompts from the selected day's schedule."""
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

async def _flush(user: AuthUser, actor: str = "user") -> list[dict]:
    return await store.flush_recorded_actions(user, ACTION_SINK.get(), actor)


async def check_time(user: AuthUser, start: str, end: str, timezone: str, location: str = "", exclude_id: str | None = None):
    """Raise 409 with alternatives when the time clashes or breaks a preference."""
    items = await agenda_items(user, *check_window(start, end, timezone), timezone)
    overlaps, transitions = calendar_conflicts(start, end, timezone, items, location, exclude_id)
    warnings = todo_clashes(start, end, timezone, items) + preference_warnings(start, end)
    if overlaps or transitions or warnings:
        alternatives = suggest_open_times(start, end, timezone, items) if overlaps else []
        raise HTTPException(status_code=409, detail={
            "reason": " ".join(([f"Overlaps with {', '.join(overlaps)}."] if overlaps else []) + transitions + warnings),
            "alternatives": alternatives,
        })


def _google_time(text: str, timezone: str, all_day: bool) -> dict:
    return {"date": text[:10]} if all_day else {"dateTime": text, "timeZone": timezone}


def _stored_time(text: str, timezone: str, all_day: bool) -> str:
    if all_day:
        return f"{text[:10]}T00:00:00+00:00"
    moment = datetime.fromisoformat(text)
    return (moment if moment.tzinfo else moment.replace(tzinfo=zone_for(timezone))).isoformat()


def _check_order(start: str, end: str, timezone: str, all_day: bool):
    try:
        first, last = (datetime.fromisoformat(_stored_time(text, timezone, all_day)) for text in (start, end))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Use a real date and time.") from exc
    if last <= first:
        raise HTTPException(status_code=422, detail="The end has to come after the start.")


async def _pick_target(user: AuthUser, choice: str, calendars: list[dict]) -> WriteTarget | None:
    """Where a new event goes besides Lately. None keeps it in Lately only."""
    if choice == "default":
        return DEFAULT_TARGET.get() if CURRENT_ACCOUNTS.get() else None
    if choice == CAL_ACCOUNT:
        return None
    chosen = next((c for c in calendars if c["id"] == choice), None)
    if not chosen:
        raise HTTPException(status_code=404, detail="That calendar isn't connected.")
    if chosen.get("account_id") is None:
        return None
    if not chosen.get("writable"):
        raise HTTPException(status_code=403, detail=f'{chosen["name"]} is read-only, so Lately can\'t add events there.')
    return WriteTarget(chosen["account_id"], chosen["external_id"])


async def create_event_everywhere(user: AuthUser, input_data: NewEventInput, origin: str = "manual",
                                  origin_note: str = "", actor: str = "user", link_group: str | None = None) -> dict:
    """Save a new event in Lately and on the user's default calendar.

    New events live in Lately and on the default Google
    calendar. With no Google account, or "Only in Lately" as the default, the
    event stays in Lately. One Undo covers both copies.
    """
    timezone, all_day = input_data.timezone, input_data.all_day
    _check_order(input_data.start, input_data.end, timezone, all_day)
    store.check_recurrence(input_data.recurrence, _stored_time(input_data.start, timezone, all_day))
    cal_calendar = await ensure_cal_calendar(user)
    calendars = await list_calendars(user)
    accounts = {a["id"]: a for a in await list_accounts(user)}
    target = await _pick_target(user, input_data.calendar, calendars)

    values = {
        "calendar_id": cal_calendar["id"],
        "title": input_data.title, "description": input_data.description, "location": input_data.location,
        "starts_at": _stored_time(input_data.start, timezone, all_day),
        "ends_at": _stored_time(input_data.end, timezone, all_day),
        "all_day": all_day, "timezone": timezone, "origin": origin, "origin_note": origin_note,
    }
    if link_group:
        values["link_group"] = link_group
    if not target:
        if input_data.recurrence:
            values["recurrence"] = input_data.recurrence
        row, action = await store.create_store_event(user, values, actor=actor)
        return {"item": store_item(row, cal_calendar.get("color", "#7C6CF2")), "event_id": row["id"],
                "action_id": action["id"], "entries": [action]}

    body = {"summary": input_data.title, "location": input_data.location, "description": input_data.description,
            "start": _google_time(input_data.start, timezone, all_day), "end": _google_time(input_data.end, timezone, all_day)}
    if input_data.recurrence:
        body["recurrence"] = input_data.recurrence
    if link_group:
        # Kept on the Google copy, so sync can tell which to-do a block is for.
        body["extendedProperties"] = {"private": {sync.TASK_MARK: link_group}}
    emails = {i: a["account_email"] for i, a in accounts.items()}
    calendar = sync.find_calendar(calendars, target.account_id, target.calendar_id, emails)
    # Held so a sync running now can't store the same event first.
    async with sync.lock_for(user):
        try:
            saved = await run_in_threadpool(insert_event, body, target)
        except HttpError as exc:
            raise HTTPException(status_code=502, detail=f"Google didn't save the event: {exc.reason}") from exc
        if not input_data.recurrence:
            if ACTION_SINK.get():
                ACTION_SINK.get().clear()  # the entry below covers it
            row, action = await store.create_store_event(user, {
                **values, "calendar_id": (calendar or cal_calendar)["id"], "external_id": saved["id"], "etag": saved.get("etag"),
            }, actor=actor)
            await store.link_google_copy(user, row, action["id"], {
                "account_id": target.account_id, "calendar_id": target.calendar_id, "event_id": saved["id"]})
    item = google_item({**saved, "accessRole": "owner", "color": (calendar or {}).get("color"),
                        "calendarName": (calendar or {}).get("name") or "Google Calendar"}, timezone)
    if input_data.recurrence:
        # Google owns the series; its meetings come back through sync.
        entries = await _flush(user, actor)
        await sync.absorb(user, target.account_id, target.calendar_id)
        return {"item": item, "event_id": None, "action_id": entries[0]["id"] if entries else None, "entries": entries}
    return {"item": item, "event_id": row["id"], "action_id": action["id"], "entries": [action]}


def _split_occurrence(event_id: str) -> tuple[str, datetime | None]:
    row_id, _, stamp = event_id.partition("_")
    if not stamp:
        return row_id, None
    try:
        return row_id, datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=utc.utc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="That event is gone.") from exc


async def _google_account(user: AuthUser, account_id: str | None) -> str:
    """The connected Google account to write to, or a plain reason why not."""
    connected = CURRENT_ACCOUNTS.get()
    if any(a.id == account_id for a in connected) or (connected and not account_id):
        return account_id or connected[0].id
    row = next((a for a in await list_accounts(user) if a["id"] == account_id), None)
    if row and row["provider"] != "google":
        raise HTTPException(status_code=403, detail="Change this one in the Apple Calendar app. Lately can only read it.")
    raise HTTPException(status_code=409, detail="Connect Google Calendar to continue.")


async def change_event(user: AuthUser, event_id: str, changes: dict, timezone: str, calendar_id: str = "primary",
                       account_id: str | None = None, actor: str = "user") -> dict:
    """Change some fields of one event, wherever it lives.

    `changes` may hold title, location, description, and start with end (plus
    all_day). For a repeating event only the given meeting changes.
    """
    all_day = bool(changes.get("all_day"))
    if "start" in changes:
        _check_order(changes["start"], changes["end"], timezone, all_day)
    if account_id == CAL_ACCOUNT:
        values = {k: changes[k] for k in ("title", "location", "description") if k in changes}
        if "start" in changes:
            values.update({"starts_at": _stored_time(changes["start"], timezone, all_day),
                           "ends_at": _stored_time(changes["end"], timezone, all_day), "all_day": all_day, "timezone": timezone})
        row_id, moment = _split_occurrence(event_id)
        if not moment:
            row, action = await store.update_store_event(user, row_id, values, actor=actor)
            return {"item": store_item(row), "entries": [action]}
        row, action = await store.split_occurrence(user, await store.get_store_event(user, row_id), moment, values, actor)
        return {"item": store_item(row), "entries": [action]}

    account_id = await _google_account(user, account_id)
    body = {google: changes[ours] for ours, google in (("title", "summary"), ("location", "location"), ("description", "description")) if ours in changes}
    if "start" in changes:
        body.update({"start": _google_time(changes["start"], timezone, all_day), "end": _google_time(changes["end"], timezone, all_day)})
    sync.mark_own(user, event_id)
    try:
        saved = await run_in_threadpool(lambda: replace_event(get_event(account_id, calendar_id, event_id), body))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Calendar update failed: {exc}") from exc
    entries = await _flush(user, actor)
    await sync.absorb(user, account_id, calendar_id)
    return {"item": google_item({**saved, "accessRole": "owner"}, timezone), "entries": entries}


async def drop_event(user: AuthUser, event_id: str, calendar_id: str = "primary", account_id: str | None = None,
                     series: bool = False, actor: str = "user") -> list[dict]:
    """Delete one event, or the whole series it belongs to."""
    if account_id == CAL_ACCOUNT:
        row_id, moment = _split_occurrence(event_id)
        if moment and not series:
            row = await store.get_store_event(user, row_id)
            lines = [*(row.get("recurrence") or []), store.skip_line(moment)]
            _, action = await store.update_store_event(user, row_id, {"recurrence": lines}, actor=actor)
            return [action]
        return [await store.delete_store_event(user, row_id, actor=actor)]
    account_id = await _google_account(user, account_id)
    if series:
        event_id = sync.series_of(event_id)
    sync.mark_own(user, event_id)
    try:
        await run_in_threadpool(lambda: remove_event(get_event(account_id, calendar_id, event_id)))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Calendar deletion failed: {exc}") from exc
    entries = await _flush(user, actor)
    await sync.absorb(user, account_id, calendar_id)
    return entries


def _ids(entries: list[dict]) -> dict:
    ids = [entry["id"] for entry in entries]
    return {"action_id": ids[-1] if ids else None, "action_ids": ids}


@router.post("/api/events")
async def create_event(input_data: NewEventInput, user: AuthUser = Depends(any_calendar_user)):
    zone_for(input_data.timezone)
    _check_order(input_data.start, input_data.end, input_data.timezone, input_data.all_day)
    await load_user_facts(user)
    if not input_data.confirmed and not input_data.all_day:
        await check_time(user, input_data.start, input_data.end, input_data.timezone, input_data.location)
    result = await create_event_everywhere(user, input_data)
    return {"item": result["item"], "event_id": result["event_id"], **_ids(result["entries"])}


@router.put("/api/events/{event_id}")
async def update_event(event_id: str, input_data: EventInput, timezone: str = DEFAULT_TIMEZONE,
                       calendar_id: str = "primary", account_id: str | None = None, confirmed: bool = False,
                       user: AuthUser = Depends(any_calendar_user)):
    """Save the event editor, after the usual checks."""
    zone_for(timezone)
    _check_order(input_data.start, input_data.end, timezone, input_data.all_day)
    await load_user_facts(user)
    if account_id != CAL_ACCOUNT:
        await _google_account(user, account_id)
    if not confirmed and not input_data.all_day:
        await check_time(user, input_data.start, input_data.end, timezone, input_data.location, event_id)
    result = await change_event(user, event_id, input_data.model_dump(), timezone, calendar_id, account_id)
    # The old website reads the flat shape; the app reads `item`.
    return {**legacy_event(result["item"]), "item": result["item"], **_ids(result["entries"])}


@router.delete("/api/events/{event_id}")
async def delete_event(event_id: str, calendar_id: str = "primary", account_id: str | None = None, series: bool = False,
                       user: AuthUser = Depends(any_calendar_user)):
    entries = await drop_event(user, event_id, calendar_id, account_id, series)
    return {"message": "Event deleted.", **_ids(entries)}
