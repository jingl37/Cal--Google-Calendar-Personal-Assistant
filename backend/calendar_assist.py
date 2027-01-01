"""Google Calendar access across every account a user has connected.

A request binds the signed-in user's accounts with `set_calendar_accounts`.
Reads cover every visible calendar on every account; writes go to the
user's default calendar unless the event already lives somewhere else.
"""

from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone as utc_timezone

from dateutil import parser
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = ["https://www.googleapis.com/auth/calendar"]
WRITABLE_ROLES = ("owner", "writer")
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
    # Calendars as stored in Lately (external_id, name, color, access_role,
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
    """Bind one signed-in user's accounts to the current request context.

    No default target means new events stay in Lately only.
    """
    CURRENT_ACCOUNTS.set(tuple(accounts))
    DEFAULT_TARGET.set(default_target)


def set_calendar_credentials(credentials):
    """Single-account shortcut, kept for scripts and tests."""
    set_calendar_accounts([BoundAccount(id=LEGACY_ACCOUNT_ID, credentials=credentials)], WriteTarget(LEGACY_ACCOUNT_ID))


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
    """Every calendar on one Google account that Lately should read.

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


def list_events_in_window(start_iso: str, end_iso: str, single_events: bool = True, skip: frozenset = frozenset()):
    """Collect events across every visible calendar, tagged with their source.

    `skip` holds (account id, calendar id) pairs already read from Lately's store.
    """
    collected = []
    for account in bound_accounts():
        service = account.service()
        for calendar in readable_calendars(account):
            if (account.id, calendar["external_id"]) in skip:
                continue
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
    """Remove the fields Lately adds before sending an event back to Google."""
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
        raise PermissionError(f'"{event.get("summary", "That event")}" is on a read-only calendar, so Lately can\'t change it.')
    before = _strip_tags(event)
    body = {**before, **changes}
    saved = get_calendar_service(account_id).events().update(calendarId=calendar_id, eventId=event["id"], body=body).execute()
    _record("update", account_id, calendar_id, event["id"], summary_label or f'Changed "{before.get("summary", "event")}"', before=before, after=saved)
    saved.update({"calendarId": calendar_id, "accountId": account_id})
    return saved


def remove_event(event: dict, summary_label: str | None = None) -> None:
    account_id, calendar_id = event["accountId"], event["calendarId"]
    if event.get("accessRole") not in WRITABLE_ROLES:
        raise PermissionError(f'"{event.get("summary", "That event")}" is on a read-only calendar, so Lately can\'t delete it.')
    try:
        get_calendar_service(account_id).events().delete(calendarId=calendar_id, eventId=event["id"]).execute()
    except HttpError as exc:
        # A 410 means the event was already removed, which is the desired end state.
        if exc.resp.status not in (404, 410):
            raise
    _record("delete", account_id, calendar_id, event["id"], summary_label or f'Deleted "{event.get("summary", "event")}"', before=_strip_tags(event))


def restore_event(account_id: str, calendar_id: str, event_id: str, body: dict) -> dict:
    """Bring back a deleted event, keeping its id when Google still has it."""
    events = get_calendar_service(account_id).events()
    try:
        return events.patch(calendarId=calendar_id, eventId=event_id, body={"status": "confirmed"}).execute()
    except HttpError as exc:
        if exc.resp.status not in (400, 403, 404, 410):
            raise
        return events.insert(calendarId=calendar_id, body={**body, "status": "confirmed"}).execute()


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


def event_start(event):
    """Sortable start moment for an event, tolerating all-day and malformed entries."""
    value = event.get("start", {})
    text = value.get("dateTime") or value.get("date")
    if not text:
        return datetime.max.replace(tzinfo=utc_timezone.utc)
    moment = parser.isoparse(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=utc_timezone.utc)
