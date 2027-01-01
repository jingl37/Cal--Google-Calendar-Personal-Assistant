"""Google sync: keep a copy of every Google event in Lately's own store.

Each calendar is read once in full, then only its changes are fetched with
Google's sync token. When something Lately already knows about
changes outside Lately, Lately asks before updating its copy, so the change lands in
the Inbox as an "Accept change?" card. New events simply appear.

Changes are picked up when the app asks for the agenda (at most every
SYNC_EVERY), and right away through Google's push notices when PUBLIC_API_URL
is set. Changes Lately makes itself are never reported back as outside changes.
"""

import asyncio
import hashlib
import hmac
import logging
import re
import time
import uuid
from datetime import date, datetime, timedelta, timezone

from googleapiclient.errors import HttpError
from starlette.concurrency import run_in_threadpool

import config
import store
from calendar_assist import CURRENT_ACCOUNTS, WRITABLE_ROLES, restore_event
from supabase_store import AuthUser, rest

log = logging.getLogger("lately.sync")

PAST, FUTURE = timedelta(days=60), timedelta(days=400)
# The full read is repeated monthly so the far end of the window keeps moving.
FULL_EVERY = timedelta(days=30)
# What the store can answer on its own; anything further out is read live.
SERVES_PAST, SERVES_FUTURE = timedelta(days=55), timedelta(days=360)
SYNC_EVERY = 25  # seconds
OWN_FOR = 300  # seconds
CHUNK = 300
TASK_MARK = "calTask"  # on a Google event: the to-do this time is blocked for
SHOWN = ("title", "location", "starts_at", "ends_at", "all_day")

_locks: dict[str, asyncio.Lock] = {}
_synced_at: dict[str, float] = {}
_own: dict[tuple[str, str], float] = {}


def lock_for(user: AuthUser) -> asyncio.Lock:
    return _locks.setdefault(user.id, asyncio.Lock())


def mark_own(user: AuthUser, event_id: str):
    """Remember a change Lately made, so its echo isn't taken for an outside one."""
    now = time.monotonic()
    for key in [k for k, until in _own.items() if until < now]:
        del _own[key]
    _own[(user.id, event_id)] = now + OWN_FOR
    # A change to one meeting comes back under its own id; a change to a whole
    # series comes back once per meeting, matched through series_of.


def series_of(event_id: str) -> str:
    """The series a Google meeting belongs to ("abc_20270111T150000Z" -> "abc")."""
    match = re.match(r"^(.+)_\d{8}(T\d{6}Z)?$", event_id)
    return match[1] if match else event_id


def _is_own(user: AuthUser, item: dict) -> bool:
    now = time.monotonic()
    ids = (item["id"], item.get("recurringEventId") or series_of(item["id"]))
    return any(_own.get((user.id, i), 0) > now for i in ids)


# ---------------------------------------------------------------------------
# Google event <-> store row
# ---------------------------------------------------------------------------

def _moment(side: dict) -> tuple[str, bool]:
    if side.get("dateTime"):
        moment = datetime.fromisoformat(side["dateTime"])
        return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).isoformat(), False
    return f'{side["date"]}T00:00:00+00:00', True


def to_row(user: AuthUser, calendar: dict, item: dict) -> dict | None:
    if not item.get("start") or not item.get("end"):
        return None
    starts_at, all_day = _moment(item["start"])
    ends_at, _ = _moment(item["end"])
    if datetime.fromisoformat(ends_at) < datetime.fromisoformat(starts_at):
        ends_at = starts_at
    return {
        "user_id": user.id, "calendar_id": calendar["id"], "external_id": item["id"],
        "title": item.get("summary") or "Untitled event", "description": item.get("description") or "",
        "location": item.get("location") or "", "starts_at": starts_at, "ends_at": ends_at, "all_day": all_day,
        "timezone": item["start"].get("timeZone") or "UTC",
        "status": "tentative" if item.get("status") == "tentative" else "confirmed",
        "etag": item.get("etag"), "external_updated_at": item.get("updated"),
    }


def _task_link(item: dict) -> dict:
    """A block that comes back (after Undo) is tied to its to-do again."""
    mark = ((item.get("extendedProperties") or {}).get("private") or {}).get(TASK_MARK, "")
    try:
        return {"origin": "block", "link_group": str(uuid.UUID(mark))}
    except ValueError:
        return {"origin": "sync", "link_group": None}


def _same(old: dict, new: dict) -> bool:
    for key in SHOWN:
        a, b = old.get(key), new.get(key)
        if key in ("starts_at", "ends_at"):
            a, b = datetime.fromisoformat(a), datetime.fromisoformat(b)
        if (a or "") != (b or ""):
            return False
    return True


def _google_times(row: dict) -> dict:
    if row["all_day"]:
        return {"start": {"date": row["starts_at"][:10], "dateTime": None}, "end": {"date": row["ends_at"][:10], "dateTime": None}}
    zone = row.get("timezone") or "UTC"
    return {"start": {"dateTime": row["starts_at"], "timeZone": zone, "date": None},
            "end": {"dateTime": row["ends_at"], "timeZone": zone, "date": None}}


def can_put_back(calendar: dict, item: dict) -> bool:
    """Whether Lately may restore the event: not on read-only calendars or other people's invites."""
    organizer = item.get("organizer")
    mine = not organizer or organizer.get("self") or item.get("guestsCanModify")
    return calendar.get("access_role") in WRITABLE_ROLES and bool(mine)


# ---------------------------------------------------------------------------
# Tokens: the date of the last full read is kept in front of Google's token
# ---------------------------------------------------------------------------

def _pack(token: str, day: date) -> str:
    return f"{day.isoformat()}|{token}"


def _unpack(value: str | None) -> str | None:
    day, _, token = (value or "").partition("|")
    try:
        fresh = datetime.now(timezone.utc).date() - date.fromisoformat(day) < FULL_EVERY
    except ValueError:
        return None
    return token if token and fresh else None


def is_synced(calendar: dict) -> bool:
    """Whether the store holds this calendar. An old token still counts until it is replaced."""
    return bool(calendar.get("sync_token"))


def serves(start: datetime, end: datetime) -> bool:
    now = datetime.now(timezone.utc)
    return start > now - SERVES_PAST and end < now + SERVES_FUTURE


# ---------------------------------------------------------------------------
# Reading from Google
# ---------------------------------------------------------------------------

def _fetch(service, calendar_id: str, token: str | None) -> tuple[list[dict], str | None]:
    """All pages of a full read (no token) or of the changes since a token."""
    now = datetime.now(timezone.utc)
    window = {"syncToken": token} if token else {
        "timeMin": (now - PAST).isoformat(), "timeMax": (now + FUTURE).isoformat()}
    items, page = [], None
    while True:
        result = service.events().list(calendarId=calendar_id, singleEvents=True, maxResults=2500,
                                       pageToken=page, **window).execute()
        items.extend(result.get("items", []))
        page = result.get("nextPageToken")
        if not page:
            return items, result.get("nextSyncToken")


async def _known(user: AuthUser, calendar: dict, ids: list[str] | None = None) -> dict[str, dict]:
    params = {"user_id": f"eq.{user.id}", "calendar_id": f'eq.{calendar["id"]}', "select": "*", "order": "id.asc"}
    if ids is None:
        rows = await store.all_rows(user, "events", {**params, "external_id": "not.is.null"})
    else:
        rows = []
        for at in range(0, len(ids), 50):
            quoted = ",".join(f'"{i}"' for i in ids[at:at + 50])
            rows += await store.all_rows(user, "events", {**params, "external_id": f"in.({quoted})"})
    return {row["external_id"]: row for row in rows}


async def _insert(user: AuthUser, rows: list[dict]):
    for at in range(0, len(rows), CHUNK):
        await rest(user, "POST", "events", payload=[{"origin": "sync", **row} for row in rows[at:at + CHUNK]])


async def _patch(user: AuthUser, row_id: str, values: dict):
    await rest(user, "PATCH", "events", params={"id": f"eq.{row_id}", "user_id": f"eq.{user.id}"}, payload=values)


async def _delete(user: AuthUser, row_ids: list[str]):
    for at in range(0, len(row_ids), 50):
        await rest(user, "DELETE", "events", params={
            "id": f'in.({",".join(row_ids[at:at + 50])})', "user_id": f"eq.{user.id}"})


async def replace_window(user: AuthUser, calendar: dict, rows: dict[str, dict], start: datetime, end: datetime):
    """Make the stored copy of a phone calendar match what the phone sent for a window."""
    known = await _known(user, calendar)
    await _insert(user, [row for key, row in rows.items() if key not in known])
    for key, row in rows.items():
        if key in known and not (_same(known[key], row) and (known[key].get("description") or "") == row["description"]):
            await _patch(user, known[key]["id"], row)
    await _delete(user, [old["id"] for key, old in known.items() if key not in rows
                         and datetime.fromisoformat(old["starts_at"]) < end and datetime.fromisoformat(old["ends_at"]) > start])


async def _sync_calendar(user: AuthUser, account, calendar: dict) -> None:
    service = account.service()
    token = _unpack(calendar.get("sync_token"))
    try:
        items, next_token = await run_in_threadpool(_fetch, service, calendar["external_id"], token)
    except HttpError as exc:
        if exc.resp.status != 410 or not token:
            raise
        token = None  # Google dropped the token: start over.
        items, next_token = await run_in_threadpool(_fetch, service, calendar["external_id"], None)

    # A calendar that was synced before still gets cards for what changed since.
    first_time = not calendar.get("sync_token")
    if token and not items:
        known = {}
    else:
        known = await _known(user, calendar, [i["id"] for i in items] if token else None)
    fresh, outside, gone = [], [], []
    seen = set()
    for item in items:
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        old = known.get(item["id"])
        if item.get("status") == "cancelled":
            if old:
                gone.append((old, item))
            continue
        row = to_row(user, calendar, item)
        if not row:
            continue
        if not old:
            # Every row needs the same columns for the bulk insert.
            fresh.append({**row, **_task_link(item)})
        elif _same(old, row):
            if old.get("etag") != row["etag"]:
                await _patch(user, old["id"], row)
        elif first_time or _is_own(user, item):
            await _patch(user, old["id"], row)
        else:
            outside.append((old, row, item))
    if not token:
        # A full read lists everything in the window, so what's missing was deleted.
        now = datetime.now(timezone.utc)
        for external_id, old in known.items():
            starts = datetime.fromisoformat(old["starts_at"])
            if external_id not in seen and now - PAST < starts < now + FUTURE - timedelta(days=2):
                gone.append((old, {"id": external_id}))

    await _insert(user, fresh)
    own_gone = [old["id"] for old, item in gone if first_time or _is_own(user, item)]
    await _delete(user, own_gone)
    changes = [_change(calendar, old, row, item) for old, row, item in outside]
    changes += [_change(calendar, old, None, item) for old, item in gone if old["id"] not in own_gone]
    await _raise_cards(user, calendar, changes)
    # Last, so a failure part-way is read again next time.
    if next_token:
        day = calendar["sync_token"].partition("|")[0] if token else datetime.now(timezone.utc).date().isoformat()
        calendar["sync_token"] = _pack(next_token, date.fromisoformat(day))
        await rest(user, "PATCH", "calendars", params={"id": f'eq.{calendar["id"]}', "user_id": f"eq.{user.id}"},
                   payload={"sync_token": calendar["sync_token"]})


# ---------------------------------------------------------------------------
# "Accept change?" cards
# ---------------------------------------------------------------------------

def _change(calendar: dict, old: dict, new: dict | None, item: dict) -> dict:
    return {
        "row_id": old["id"], "external_id": old["external_id"],
        "series": item.get("recurringEventId") or series_of(old["external_id"]),
        "before": {k: old.get(k) for k in (*SHOWN, "timezone")},
        "after": {k: v for k, v in new.items() if k not in ("user_id", "calendar_id")} if new else None,
        "can_put_back": can_put_back(calendar, item),
    }


def _when(row: dict) -> str:
    """A date for all-day events, a moment otherwise. The app formats it in the phone's time zone."""
    return row["starts_at"][:10] if row["all_day"] else row["starts_at"]


def _card_text(calendar: dict, changes: list[dict]) -> tuple[str, str]:
    first = changes[0]
    title = first["before"]["title"]
    where = calendar.get("name") or "Google Calendar"
    times = f" ({len(changes)} times)" if len(changes) > 1 else ""
    if all(c["after"] is None for c in changes):
        return f'"{title}" was deleted{times}', f"It was removed from {where}."
    after = first["after"] or first["before"]
    parts = []
    if any(c["after"] and (c["before"]["starts_at"], c["before"]["ends_at"]) != (c["after"]["starts_at"], c["after"]["ends_at"]) for c in changes):
        parts.append("time")
    if after["title"] != title:
        parts.append(f'name, now "{after["title"]}"')
    if (after.get("location") or "") != (first["before"].get("location") or ""):
        parts.append(f'place, now {after["location"]}' if after.get("location") else "place")
    return f'"{title}" changed{times}', f'Changed in {where}: {" and ".join(parts) or "details"}.'


async def _raise_cards(user: AuthUser, calendar: dict, changes: list[dict]):
    """One card per event or series. A newer change updates the waiting card."""
    if not changes:
        return
    groups: dict[str, list[dict]] = {}
    for change in changes:
        groups.setdefault(change["series"], []).append(change)
    waiting = {(i.get("payload") or {}).get("key"): i for i in await rest(user, "GET", "inbox_items", params={
        "user_id": f"eq.{user.id}", "kind": "eq.outside_change", "status": "eq.pending", "select": "*"}) or []}
    for series, group in groups.items():
        # Lately can't undo what happened on a read-only calendar, so there it just
        # follows along and the card only tells you.
        applied = not all(c["can_put_back"] for c in group)
        if applied:
            await _apply(user, group)
        key = f'change:{calendar["id"]}:{series}'
        card = waiting.get(key)
        if card and bool(card["payload"].get("applied")) == applied:
            merged = {c["row_id"]: c for c in card["payload"]["changes"]}
            merged.update({c["row_id"]: c for c in group})
            group = list(merged.values())
        else:
            card = None
        title, body = _card_text(calendar, group)
        payload = {"key": key, "calendar_id": calendar["id"], "applied": applied, "changes": group,
                   "from": _when(group[0]["before"]), "to": _when(group[0]["after"]) if group[0]["after"] else None,
                   "all_day": group[0]["before"]["all_day"]}
        if card:
            await rest(user, "PATCH", "inbox_items", params={"id": f'eq.{card["id"]}', "user_id": f"eq.{user.id}"},
                       payload={"title": title, "body": body, "payload": payload})
        else:
            await store.create_inbox_item(user, "outside_change", title, body, payload)


async def _apply(user: AuthUser, changes: list[dict]):
    await _delete(user, [c["row_id"] for c in changes if c["after"] is None])
    for change in changes:
        if change["after"]:
            await _patch(user, change["row_id"], change["after"])


async def accept_change(user: AuthUser, payload: dict):
    if not payload.get("applied"):
        async with lock_for(user):
            await _apply(user, payload.get("changes") or [])


async def put_back(user: AuthUser, payload: dict):
    """Undo an outside change: restore Google to the version Lately kept."""
    if payload.get("applied"):
        return
    async with lock_for(user):
        calendar = await _calendar(user, payload.get("calendar_id"))
        account = _account(calendar)
        if not account:
            raise PermissionError("Reconnect this Google account first.")
        events = account.service().events()
        for change in payload.get("changes") or []:
            before = change["before"]
            body = {"summary": before["title"], "location": before.get("location") or "", **_google_times(before)}
            mark_own(user, change["external_id"])
            if change["after"] is None:
                plain = {**body, **{side: {k: v for k, v in body[side].items() if v} for side in ("start", "end")}}
                saved = await run_in_threadpool(restore_event, account.id, calendar["external_id"], change["external_id"], plain)
            else:
                call = events.patch(calendarId=calendar["external_id"], eventId=change["external_id"], body=body)
                saved = await run_in_threadpool(call.execute)
            mark_own(user, saved["id"])
            await _patch(user, change["row_id"], {"external_id": saved["id"], "etag": saved.get("etag")})


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

async def _calendar(user: AuthUser, calendar_id: str | None) -> dict | None:
    rows = await rest(user, "GET", "calendars", params={"id": f"eq.{calendar_id}", "user_id": f"eq.{user.id}", "select": "*"})
    return rows[0] if rows else None


def _account(calendar: dict | None):
    return next((a for a in CURRENT_ACCOUNTS.get() if calendar and a.id == calendar.get("account_id")), None)


async def sync_all(user: AuthUser, force: bool = False) -> None:
    """Bring the store up to date with every visible Google calendar.

    A calendar that can't be synced is left for the live read, so trouble
    here never hides the user's events.
    """
    if not CURRENT_ACCOUNTS.get():
        return
    async with lock_for(user):
        if not force and time.monotonic() - _synced_at.get(user.id, -SYNC_EVERY) < SYNC_EVERY:
            return
        calendars = await rest(user, "GET", "calendars", params={"user_id": f"eq.{user.id}", "select": "*"}) or []
        for calendar in calendars:
            account = _account(calendar)
            if not account or not calendar.get("visible", True):
                continue
            try:
                await _sync_calendar(user, account, calendar)
                await _watch(user, account, calendar)
            except Exception:  # noqa: BLE001 - reported, and the live read covers it
                log.exception("Google sync failed for one calendar")
        _synced_at[user.id] = time.monotonic()


async def absorb(user: AuthUser, account_id: str | None, external_id: str | None) -> None:
    """Pick up the result of Lately's own write right away."""
    async with lock_for(user):
        calendars = await rest(user, "GET", "calendars", params={"user_id": f"eq.{user.id}", "select": "*"}) or []
        calendar = find_calendar(calendars, account_id, external_id, await _emails(user))
        account = _account(calendar)
        if not account or not calendar.get("sync_token"):
            return
        try:
            await _sync_calendar(user, account, calendar)
        except Exception:  # noqa: BLE001 - the next sync tries again
            log.exception("Couldn't read back a change Lately made")


async def _emails(user: AuthUser) -> dict[str, str]:
    rows = await rest(user, "GET", "calendar_accounts", params={"user_id": f"eq.{user.id}", "select": "id,account_email"}) or []
    return {row["id"]: row["account_email"] for row in rows}


def find_calendar(calendars: list[dict], account_id: str | None, external_id: str | None, emails: dict[str, str]) -> dict | None:
    """The calendar row behind an address; "primary" means the account's own email."""
    wanted = emails.get(account_id) if external_id == "primary" else external_id
    return next((c for c in calendars if c.get("account_id") == account_id and c["external_id"] == wanted), None)


# ---------------------------------------------------------------------------
# Push notices from Google (only when the backend has a public address)
# ---------------------------------------------------------------------------

def channel_token(channel_id: str) -> str:
    return hmac.new(config.TOKEN_ENCRYPTION_KEY.encode(), channel_id.encode(), hashlib.sha256).hexdigest()


async def _watch(user: AuthUser, account, calendar: dict) -> None:
    """Ask Google to tell us about changes; renewed a day before it runs out."""
    if not config.PUBLIC_API_URL.startswith("https://"):
        return
    expires = calendar.get("watch_expires_at")
    if expires and datetime.fromisoformat(expires) > datetime.now(timezone.utc) + timedelta(days=1):
        return
    channel = str(uuid.uuid4())
    body = {"id": channel, "type": "web_hook", "address": f"{config.PUBLIC_API_URL}/api/google/changes",
            "token": channel_token(channel)}
    call = account.service().events().watch(calendarId=calendar["external_id"], body=body)
    try:
        reply = await run_in_threadpool(call.execute)
    except HttpError as exc:
        # Some calendars (shared, subscribed) can't be watched. Polling covers them.
        log.info("Google won't watch a calendar: %s", exc.resp.status)
        reply = {"expiration": (time.time() + 7 * 86400) * 1000}
        channel = None
    until = datetime.fromtimestamp(int(reply["expiration"]) / 1000, timezone.utc).isoformat()
    await rest(user, "PATCH", "calendars", params={"id": f'eq.{calendar["id"]}', "user_id": f"eq.{user.id}"}, payload={
        "watch_channel_id": channel, "watch_resource_id": reply.get("resourceId"), "watch_expires_at": until})
