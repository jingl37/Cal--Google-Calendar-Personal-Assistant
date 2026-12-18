"""Google Calendar access across every account a user has connected.

A request binds the signed-in user's accounts with `set_calendar_accounts`.
Reads cover every visible calendar on every account; writes go to the
user's default calendar unless the event already lives somewhere else.

The tool functions below are handed to the model, so their names, arguments and
docstrings are part of the agent's prompt.
"""

import json
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone as utc_timezone

from dateutil import parser
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from zoneinfo import ZoneInfo

SCOPES = ["https://www.googleapis.com/auth/calendar"]
WRITABLE_ROLES = ("owner", "writer")
# Resolving a title against the whole calendar matches events from years ago,
# so title lookups only consider a window around today.
NAME_LOOKUP_PAST = timedelta(days=30)
NAME_LOOKUP_FUTURE = timedelta(days=365)
# Read-only Google subscriptions. They are noise on the timeline and would
# raise phantom "you are double booked" warnings against every holiday.
IGNORED_CALENDAR_SUFFIXES = (
    "#holiday@group.v.calendar.google.com",
    "#contacts@group.v.calendar.google.com",
    "#weeknum@group.v.calendar.google.com",
)
LEGACY_ACCOUNT_ID = "legacy"


@dataclass
class BoundAccount:
    """One connected Google account, ready to call for this request."""

    id: str
    credentials: object
    label: str = ""
    color: str = "#7C6CF2"
    # Calendars as stored in Cal (external_id, name, color, access_role,
    # visible). None means "not synced yet": ask Google for the list.
    calendars: list[dict] | None = None
    _service: object = field(default=None, repr=False)

    def service(self):
        if self._service is None:
            self._service = build("calendar", "v3", credentials=self.credentials, cache_discovery=False)
        return self._service


@dataclass(frozen=True)
class WriteTarget:
    account_id: str
    calendar_id: str = "primary"


CURRENT_ACCOUNTS: ContextVar[tuple[BoundAccount, ...]] = ContextVar("google_calendar_accounts", default=())
DEFAULT_TARGET: ContextVar[WriteTarget | None] = ContextVar("default_write_target", default=None)
# Writes made during this request, collected so the caller can store them in
# the action log and offer Undo. None means "don't record".
ACTION_SINK: ContextVar[list | None] = ContextVar("calendar_action_sink", default=None)


def set_calendar_accounts(accounts: list[BoundAccount], default_target: WriteTarget | None = None):
    """Bind one signed-in user's accounts to the current request context."""
    CURRENT_ACCOUNTS.set(tuple(accounts))
    if default_target is None and accounts:
        default_target = WriteTarget(accounts[0].id, "primary")
    DEFAULT_TARGET.set(default_target)


def set_calendar_credentials(credentials):
    """Single-account shortcut, kept for scripts and tests."""
    set_calendar_accounts([BoundAccount(id=LEGACY_ACCOUNT_ID, credentials=credentials)])


def start_recording() -> list:
    sink: list = []
    ACTION_SINK.set(sink)
    return sink


def _record(action: str, account_id: str, calendar_id: str, event_id: str, summary: str, before=None, after=None):
    sink = ACTION_SINK.get()
    if sink is None:
        return
    sink.append({
        "action": action,
        "target_type": "google_event",
        "target_id": event_id,
        "target_ref": {"account_id": account_id, "calendar_id": calendar_id},
        "summary": summary,
        "before": before,
        "after": after,
    })


def bound_accounts() -> tuple[BoundAccount, ...]:
    accounts = CURRENT_ACCOUNTS.get()
    if not accounts:
        raise RuntimeError("Google Calendar is not connected for this user.")
    return accounts


def get_account(account_id: str | None = None) -> BoundAccount:
    accounts = bound_accounts()
    if account_id is None:
        target = DEFAULT_TARGET.get()
        account_id = target.account_id if target else accounts[0].id
    for account in accounts:
        if account.id == account_id:
            return account
    raise RuntimeError("That calendar account is not connected.")


def get_calendar_service(account_id: str | None = None):
    """Calendar client for one of the user's accounts (the default if omitted)."""
    return get_account(account_id).service()


def discover_calendars(service) -> list[dict]:
    """Every calendar on one Google account that Cal should read.

    The sidebar "selected" checkbox is deliberately ignored: un-ticking a
    calendar in Google's UI is about decluttering that view. Calendars the
    user explicitly hid are still excluded, via showHidden=False. Holiday and
    birthday feeds are left out because they clash with everything.
    """
    calendars, page_token = [], None
    while True:
        result = service.calendarList().list(pageToken=page_token, showHidden=False).execute()
        for item in result.get("items", []):
            calendar_id = item.get("id", "")
            if item.get("deleted") or any(calendar_id.endswith(suffix) for suffix in IGNORED_CALENDAR_SUFFIXES):
                continue
            calendars.append({
                "external_id": calendar_id,
                "name": item.get("summaryOverride") or item.get("summary") or calendar_id,
                "color": item.get("backgroundColor") or "#7C6CF2",
                "access_role": item.get("accessRole", "reader"),
                "primary": bool(item.get("primary")),
                "visible": True,
            })
        page_token = result.get("nextPageToken")
        if not page_token:
            break
    return calendars


def readable_calendars(account: BoundAccount) -> list[dict]:
    if account.calendars is None:
        account.calendars = discover_calendars(account.service()) or [
            {"external_id": "primary", "name": "Primary", "color": account.color, "access_role": "owner", "visible": True}
        ]
    return [calendar for calendar in account.calendars if calendar.get("visible", True)]


def list_events_in_window(start_iso: str, end_iso: str, single_events: bool = True):
    """Collect events across every visible calendar, tagged with their source."""
    collected = []
    for account in bound_accounts():
        service = account.service()
        for calendar in readable_calendars(account):
            page_token = None
            while True:
                result = service.events().list(
                    calendarId=calendar["external_id"],
                    timeMin=start_iso,
                    timeMax=end_iso,
                    singleEvents=single_events,
                    pageToken=page_token,
                    maxResults=250,
                    **({"orderBy": "startTime"} if single_events else {}),
                ).execute()
                for item in result.get("items", []):
                    # Remember the owner so edits and deletes can find it.
                    item["calendarId"] = calendar["external_id"]
                    item["accountId"] = account.id
                    item["accessRole"] = calendar.get("access_role", "reader")
                    item["calendarName"] = calendar.get("name", "")
                    item["color"] = calendar.get("color") or account.color
                    item["accountLabel"] = account.label
                    collected.append(item)
                page_token = result.get("nextPageToken")
                if not page_token:
                    break
    return sorted(collected, key=event_start)


def _strip_tags(event: dict) -> dict:
    """Remove the fields Cal adds before sending an event back to Google."""
    return {key: value for key, value in event.items()
            if key not in ("calendarId", "accountId", "accessRole", "calendarName", "color", "accountLabel")}


def insert_event(body: dict, target: WriteTarget | None = None, summary_label: str | None = None) -> dict:
    """Insert an event on a target calendar and record it for Undo."""
    target = target or DEFAULT_TARGET.get() or WriteTarget(get_account().id)
    saved = get_calendar_service(target.account_id).events().insert(calendarId=target.calendar_id, body=body).execute()
    _record("create", target.account_id, target.calendar_id, saved["id"], summary_label or f'Added "{body.get("summary", "event")}"', after=saved)
    saved.update({"calendarId": target.calendar_id, "accountId": target.account_id})
    return saved


def replace_event(event: dict, changes: dict, summary_label: str | None = None) -> dict:
    """Apply changes to an event fetched by list_events_in_window."""
    account_id, calendar_id = event["accountId"], event["calendarId"]
    if event.get("accessRole") not in WRITABLE_ROLES:
        raise PermissionError(f'"{event.get("summary", "That event")}" is on a read-only calendar, so Cal can\'t change it.')
    before = _strip_tags(event)
    body = {**before, **changes}
    saved = get_calendar_service(account_id).events().update(calendarId=calendar_id, eventId=event["id"], body=body).execute()
    _record("update", account_id, calendar_id, event["id"], summary_label or f'Changed "{before.get("summary", "event")}"', before=before, after=saved)
    saved.update({"calendarId": calendar_id, "accountId": account_id})
    return saved


def remove_event(event: dict, summary_label: str | None = None) -> None:
    account_id, calendar_id = event["accountId"], event["calendarId"]
    if event.get("accessRole") not in WRITABLE_ROLES:
        raise PermissionError(f'"{event.get("summary", "That event")}" is on a read-only calendar, so Cal can\'t delete it.')
    try:
        get_calendar_service(account_id).events().delete(calendarId=calendar_id, eventId=event["id"]).execute()
    except HttpError as exc:
        # A 410 means the event was already removed, which is the desired end state.
        if exc.resp.status not in (404, 410):
            raise
    _record("delete", account_id, calendar_id, event["id"], summary_label or f'Deleted "{event.get("summary", "event")}"', before=_strip_tags(event))


def get_event(account_id: str, calendar_id: str, event_id: str) -> dict:
    """Fetch one event and tag it like list_events_in_window does."""
    account = get_account(account_id)
    event = account.service().events().get(calendarId=calendar_id, eventId=event_id).execute()
    calendar = next((c for c in readable_calendars(account) if c["external_id"] == calendar_id), None)
    event.update({
        "calendarId": calendar_id,
        "accountId": account_id,
        "accessRole": (calendar or {}).get("access_role", "owner" if calendar_id == "primary" else "reader"),
    })
    return event


def create_new_calendar_event(
        summary: str,
        start_time: str,
        end_time: str,
        time_zone: str,
        description: str = None,
        location: str = None,
        recurrence: list[str] = None,
):
    """
    Creates a new event on the user's default calendar.

    Args:
        summary: The title of the event (e.g., 'Lunch with Sarah').
        start_time: Start time in ISO 8601 format (e.g., '2026-06-09T13:00:00').
        end_time: End time in ISO 8601 format (e.g., '2026-06-09T14:00:00').
        time_zone: The IANA timezone string (e.g., 'America/New_York' or 'UTC').
        description: Optional details about the event.
        location: Optional location details.
        recurrence: A list of RFC 5545 recurrence rule strings (e.g., ['FREQ=DAILY'])
    """
    event = {
        "summary": summary,
        "start": {"dateTime": start_time, "timeZone": time_zone},
        "end": {"dateTime": end_time, "timeZone": time_zone},
    }
    if description:
        event["description"] = description
    if location:
        event["location"] = location
    if recurrence:
        event["recurrence"] = recurrence

    try:
        insert_event(event)
    except HttpError as e:
        return json.dumps({"error": f"Failed to create event: {e.reason}", "status_code": e.resp.status})

    return f"Event \"{summary}\" created!"


def event_start(event):
    """Sortable start moment for an event, tolerating all-day and malformed entries."""
    value = event.get("start", {})
    text = value.get("dateTime") or value.get("date")
    if not text:
        return datetime.max.replace(tzinfo=utc_timezone.utc)
    moment = parser.isoparse(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=utc_timezone.utc)


def describe_event(event):
    """Short human label used when several events share a title."""
    start = event.get("start", {})
    where = f" ({event['accountLabel']})" if event.get("accountLabel") else ""
    return f"{event.get('summary', 'Untitled')} on {(start.get('dateTime') or start.get('date') or 'an unknown date')[:10]}{where}"


def find_events_by_name(event_name: str, on_date: str = None):
    """Internal helper returning every event near today whose title matches.

    Recurring events are left unexpanded so that acting on a class series
    affects the whole series rather than a single arbitrary instance.
    """
    now = datetime.now(utc_timezone.utc)
    wanted = event_name.strip().lower()
    candidates = list_events_in_window(
        (now - NAME_LOOKUP_PAST).isoformat(),
        (now + NAME_LOOKUP_FUTURE).isoformat(),
        single_events=False,
    )
    matches = [item for item in candidates if (item.get("summary") or "").strip().lower() == wanted]
    if on_date:
        matches = [item for item in matches if str(event_start(item).date()) == on_date]
    return sorted(matches, key=event_start)


def resolve_event(event_name: str, on_date: str = None):
    """Pick the one event a title refers to, or explain why it is ambiguous."""
    matches = find_events_by_name(event_name, on_date)
    if not matches:
        return None, f'Event "{event_name}" not found.'
    # The same event copied onto several calendars is one event to the user.
    writable = [item for item in matches if item.get("accessRole") in WRITABLE_ROLES]
    if len(matches) > 1 and len({event_start(item) for item in matches}) == 1 and writable:
        matches = writable[:1]
    if len(matches) > 1:
        options = "; ".join(describe_event(item) for item in matches[:5])
        return None, f'Several events are called "{event_name}" ({options}). Ask the user which date they mean and pass it as on_date.'
    return matches[0], None


def delete_calendar_event(event_name: str, on_date: str = None):
    """
    Delete an event from the calendar using its summary/title name.

    Args:
        event_name: The exact title of the event to delete (e.g., 'Math Class').
        on_date: Optional 'YYYY-MM-DD' date used to choose between events sharing a title.
    """
    try:
        event, problem = resolve_event(event_name, on_date)
        if problem:
            return problem
        remove_event(event)
    except PermissionError as e:
        return str(e)
    except HttpError as e:
        return json.dumps({"error": f"Failed to delete event: {e.reason}", "status_code": e.resp.status})

    return f"Event \"{event_name}\" deleted!"


def get_calendar_event(start_date_time: str, end_date_time: str):
    """
    Returns all events for a chosen time frame.

    Args:
        start_date_time: Start window in ISO 8601 format (e.g., '2026-06-09T00:00:00Z').
        end_date_time: End window in ISO 8601 format (e.g., '2026-06-09T23:59:59Z').
    """
    try:
        # Recurring series are expanded so each real meeting is counted.
        return list_events_in_window(start_date_time, end_date_time)
    except HttpError as e:
        return json.dumps({"error": f"Failed to fetch events: {e.reason}", "status_code": e.resp.status})


def update_calendar_event(event_name: str, changes_to_event: dict, on_date: str = None):
    """
    Updates event by event name

    Args:
        event_name: The current summary/title of the event to modify (e.g., 'Math Class').
        changes_to_event: A dictionary containing the updated fields for the event body.
            Supported keys include:
            - 'summary': (str) New title of the event.
            - 'location': (str) New location.
            - 'description': (str) New description.
            - 'start': (dict) New start time, e.g., {'dateTime': '2026-06-09T14:00:00', 'timeZone': 'UTC'}
            - 'end': (dict) New end time, e.g., {'dateTime': '2026-06-09T15:00:00', 'timeZone': 'UTC'}
        on_date: Optional 'YYYY-MM-DD' date used to choose between events sharing a title.

    """
    try:
        event, problem = resolve_event(event_name, on_date)
        if problem:
            return problem
        replace_event(event, changes_to_event)
    except PermissionError as e:
        return str(e)
    except HttpError as e:
        return json.dumps({"error": f"Failed to update event: {e.reason}", "status_code": e.resp.status})

    return f"Event \"{event_name}\" updated!"


def is_calendar_slot_free(start_date_time: str, end_date_time: str):
    """
    Determines if a time slot is free given start and end time

     Args:
        start_date_time: Start window in ISO 8601 format (e.g., '2026-06-09T00:00:00Z').
        end_date_time: End window in ISO 8601 format (e.g., '2026-06-09T23:59:59Z').

    """
    events = get_calendar_event(start_date_time, end_date_time)

    if isinstance(events, str):
        return events

    return not events


def get_calendar_free_slot(date: str, time_zone: str, start_time: str = "T00:00:00", end_time: str = "T23:59:59"):
    """Returns available free time slots for a given date.

    Args:
        date: The date to check in YYYY-MM-DD format (e.g., '2026-06-09').
        time_zone: The IANA timezone string (e.g., 'America/New_York' or 'UTC').
        start_time: Optional limit start (e.g., 'T09:00:00').
        end_time: Optional limit end (e.g., 'T17:00:00').
    """
    window_start = parser.isoparse(f"{date}{start_time}").replace(tzinfo=ZoneInfo(time_zone))
    window_end = parser.isoparse(f"{date}{end_time}").replace(tzinfo=ZoneInfo(time_zone))

    try:
        events = list_events_in_window(window_start.isoformat(), window_end.isoformat())
    except HttpError as e:
        return json.dumps({"error": f"Failed to fetch events: {e.reason}", "status_code": e.resp.status})

    taken_slots = []
    for event in events:
        start = event.get("start", {}).get("dateTime")
        end = event.get("end", {}).get("dateTime")
        # Skip all-day events (they only have "date", not "dateTime") or malformed events
        if not start or not end:
            continue
        taken_slots.append((parser.isoparse(start), parser.isoparse(end)))

    taken_slots.sort(key=lambda x: x[0])

    free_slots = []
    current = window_start
    for slot_start, slot_end in taken_slots:
        if slot_start > current:
            free_slots.append(f"{current.isoformat()} → {slot_start.isoformat()}")
        if slot_end > current:
            current = slot_end

    if current < window_end:
        free_slots.append(f"{current.isoformat()} → {window_end.isoformat()}")

    return free_slots
