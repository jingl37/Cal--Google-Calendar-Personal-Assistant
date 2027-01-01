"""Lately's own store: tasks, Lately-only events, inbox items and the action log.

Every write that a person would want to take back goes through `log_action`,
and `undo_action` reverses it. Rows are read and written as the signed-in
user, so row-level security stays the final ownership check.
"""

import hashlib
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from dateutil.rrule import rrulestr
from fastapi import HTTPException
from googleapiclient.errors import HttpError
from starlette.concurrency import run_in_threadpool

from calendar_assist import get_calendar_service, restore_event
from supabase_store import AuthUser, admin_rest, rest

TASK_FIELDS = ("title", "notes", "due_at", "estimate_minutes", "status", "committed", "remind_at",
               "completed_at", "rolled_over_count", "origin", "origin_note", "block_event_id")
EVENT_FIELDS = ("calendar_id", "title", "description", "location", "starts_at", "ends_at", "all_day",
                "timezone", "status", "origin", "origin_note", "link_group", "recurrence", "external_id", "etag")
# Google adds these on save; sending stale copies back makes an update fail.
GOOGLE_READ_ONLY = ("id", "etag", "sequence", "htmlLink", "created", "updated", "iCalUID",
                    "creator", "organizer", "kind", "hangoutLink", "conferenceData")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _only(values: dict, fields: tuple[str, ...]) -> dict:
    return {key: value for key, value in values.items() if key in fields}


# ---------------------------------------------------------------------------
# Action log
# ---------------------------------------------------------------------------

async def log_action(user: AuthUser, actor: str, action: str, target_type: str, target_id: str,
                     summary: str, before=None, after=None, target_ref=None) -> dict:
    rows = await rest(user, "POST", "action_log", prefer="return=representation", payload={
        "user_id": user.id, "actor": actor, "action": action, "target_type": target_type,
        "target_id": str(target_id), "target_ref": target_ref or {}, "summary": summary,
        "before": before, "after": after,
    })
    return rows[0]


async def flush_recorded_actions(user: AuthUser, sink: list | None, actor: str) -> list[dict]:
    """Store the Google writes a request made, so each one can be undone."""
    saved = []
    # Emptied in place: an agent turn makes several writes with the same sink.
    items = list(sink or [])
    if sink:
        sink.clear()
    for item in items:
        saved.append(await log_action(user, actor, item["action"], item["target_type"], item["target_id"],
                                      item["summary"], item.get("before"), item.get("after"), item.get("target_ref")))
    return saved


async def list_actions(user: AuthUser, limit: int = 20) -> list[dict]:
    return await rest(user, "GET", "action_log", params={
        "user_id": f"eq.{user.id}", "select": "id,actor,action,target_type,summary,created_at,undone_at",
        "order": "created_at.desc", "limit": str(limit),
    }) or []


async def undo_action(user: AuthUser, action_id: str) -> dict:
    import sync  # here, because sync also imports this module

    rows = await rest(user, "GET", "action_log", params={"id": f"eq.{action_id}", "user_id": f"eq.{user.id}", "select": "*"})
    if not rows:
        raise HTTPException(status_code=404, detail="Nothing to undo there.")
    entry = rows[0]
    if entry.get("undone_at"):
        raise HTTPException(status_code=409, detail="That was already undone.")

    # Google reports our own undo back on the next sync; it isn't an outside change.
    google = (entry.get("after") or {}).get("google") if entry["target_type"] == "event" else None
    ref = google or (entry.get("target_ref") if entry["target_type"] == "google_event" else None)
    if ref:
        sync.mark_own(user, google["event_id"] if google else entry["target_id"])

    kind, action = entry["target_type"], entry["action"]
    if kind in ("task", "event"):
        await _undo_store(user, "tasks" if kind == "task" else "events", action, entry)
    elif kind == "google_event":
        restored = await _undo_google(entry)
        if restored:
            sync.mark_own(user, restored["id"])
    elif kind != "habit":  # a forgotten habit comes back once this entry is marked undone
        raise HTTPException(status_code=400, detail="Lately can't undo that kind of change yet.")

    await rest(user, "PATCH", "action_log", params={"id": f"eq.{action_id}"}, payload={"undone_at": now_iso()})
    if ref:
        await sync.absorb(user, ref.get("account_id"), ref.get("calendar_id"))
    return {"undone": True, "summary": entry["summary"], "action": action, "target_type": kind, "target_id": entry["target_id"]}


async def _undo_store(user: AuthUser, table: str, action: str, entry: dict):
    target = {"id": f"eq.{entry['target_id']}", "user_id": f"eq.{user.id}"}
    if action == "create":
        google = (entry.get("after") or {}).get("google")
        if google:
            # The event was also copied to Google; take that copy back too.
            await _undo_google({"action": "create", "target_id": google["event_id"], "target_ref": google})
        await rest(user, "DELETE", table, params=target)
        series = (entry.get("after") or {}).get("series")
        if series:
            # It was one changed meeting of a repeating event: bring the original back.
            where = {"id": f"eq.{series['id']}", "user_id": f"eq.{user.id}"}
            rows = await rest(user, "GET", table, params={**where, "select": "recurrence"})
            if rows:
                await rest(user, "PATCH", table, params=where, payload={
                    "recurrence": [line for line in rows[0]["recurrence"] or [] if line != series["line"]]})
    elif action == "update":
        fields = TASK_FIELDS if table == "tasks" else EVENT_FIELDS
        before = _only(entry["before"] or {}, fields)
        await rest(user, "PATCH", table, params=target, payload=await _with_live_block(user, table, entry["target_id"], before))
    elif action == "delete":
        await rest(user, "POST", table, payload=await _with_live_block(user, table, entry["target_id"], entry["before"]))


async def _with_live_block(user: AuthUser, table: str, task_id: str, row: dict) -> dict:
    """A to-do's old row may name a block that is gone, or that came back from
    Google under a new id. Point it at one that exists."""
    if table != "tasks" or not row.get("block_event_id"):
        return row
    blocks = await rest(user, "GET", "events", params={
        "user_id": f"eq.{user.id}", "link_group": f"eq.{task_id}", "origin": "eq.block", "select": "id", "order": "starts_at.asc"}) or []
    ids = [b["id"] for b in blocks]
    return row if row["block_event_id"] in ids else {**row, "block_event_id": ids[0] if ids else None}


async def _undo_google(entry: dict):
    ref = entry.get("target_ref") or {}
    account_id, calendar_id, event_id = ref.get("account_id"), ref.get("calendar_id", "primary"), entry["target_id"]

    def run():
        events = get_calendar_service(account_id).events()
        if entry["action"] == "create":
            try:
                events.delete(calendarId=calendar_id, eventId=event_id).execute()
            except HttpError as exc:
                if exc.resp.status not in (404, 410):
                    raise
        elif entry["action"] == "update":
            body = {k: v for k, v in (entry["before"] or {}).items() if k not in GOOGLE_READ_ONLY}
            # A patch merges, so clear the other kind of time (all-day or timed).
            for side in ("start", "end"):
                if side in body:
                    body[side] = {"date": None, "dateTime": None, **body[side]}
            return events.patch(calendarId=calendar_id, eventId=event_id, body=body).execute()
        elif entry["action"] == "delete":
            body = {k: v for k, v in (entry["before"] or {}).items() if k not in GOOGLE_READ_ONLY}
            return restore_event(account_id, calendar_id, event_id, body)

    try:
        return await run_in_threadpool(run)
    except HttpError as exc:
        raise HTTPException(status_code=502, detail="Google wouldn't take the change back. Try again in a moment.") from exc


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

async def list_tasks(user: AuthUser, status: str | None = "open", due_before: str | None = None) -> list[dict]:
    params = {"user_id": f"eq.{user.id}", "select": "*", "order": "due_at.asc.nullslast,created_at.asc"}
    if status:
        params["status"] = f"eq.{status}"
    if due_before:
        params["due_at"] = f"lt.{due_before}"
    return await rest(user, "GET", "tasks", params=params) or []


async def get_task(user: AuthUser, task_id: str) -> dict:
    rows = await rest(user, "GET", "tasks", params={"id": f"eq.{task_id}", "user_id": f"eq.{user.id}", "select": "*"})
    if not rows:
        raise HTTPException(status_code=404, detail="That task is gone.")
    return rows[0]


async def create_task(user: AuthUser, values: dict, actor: str = "user") -> tuple[dict, dict]:
    rows = await rest(user, "POST", "tasks", prefer="return=representation",
                      payload={**_only(values, TASK_FIELDS), "user_id": user.id})
    task = rows[0]
    action = await log_action(user, actor, "create", "task", task["id"], f'Added task "{task["title"]}"', after=task)
    return task, action


async def update_task(user: AuthUser, task_id: str, changes: dict, actor: str = "user", summary: str | None = None) -> tuple[dict, dict]:
    before = await get_task(user, task_id)
    rows = await rest(user, "PATCH", "tasks", prefer="return=representation",
                      params={"id": f"eq.{task_id}", "user_id": f"eq.{user.id}"}, payload=_only(changes, TASK_FIELDS))
    task = rows[0]
    action = await log_action(user, actor, "update", "task", task_id, summary or f'Changed task "{task["title"]}"',
                              before=before, after=task)
    return task, action


async def delete_task(user: AuthUser, task_id: str, actor: str = "user") -> dict:
    before = await get_task(user, task_id)
    await rest(user, "DELETE", "tasks", params={"id": f"eq.{task_id}", "user_id": f"eq.{user.id}"})
    return await log_action(user, actor, "delete", "task", task_id, f'Deleted task "{before["title"]}"', before=before)


# ---------------------------------------------------------------------------
# Lately-only events
# ---------------------------------------------------------------------------

def _until_in_utc(rule: str) -> str:
    """dateutil needs UNTIL in UTC; a bare date means the end of that day."""
    return re.sub(r"UNTIL=(\d{8})(T\d{6})?Z?", lambda m: f"UNTIL={m[1]}{m[2] or 'T235959'}Z", rule)


def occurrence_id(row_id: str, start: datetime) -> str:
    return f'{row_id}_{start.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")}'


def skip_line(moment: datetime) -> str:
    return f'EXDATE:{moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")}'


def expand(row: dict, start: datetime, end: datetime) -> list[dict]:
    """A repeating Lately event as one row per meeting inside the window."""
    lines = row.get("recurrence") or []
    zone = ZoneInfo(row.get("timezone") or "UTC")
    first = datetime.fromisoformat(row["starts_at"]).astimezone(zone)
    length = datetime.fromisoformat(row["ends_at"]) - datetime.fromisoformat(row["starts_at"])
    skipped = {line.removeprefix("EXDATE:") for line in lines if line.startswith("EXDATE:")}
    found = []
    for line in lines:
        if line.startswith("EXDATE"):
            continue
        rule = rrulestr(_until_in_utc(line.removeprefix("RRULE:")), dtstart=first)
        # Weekly for ten years is about 520; the cap only stops a runaway rule.
        for moment in rule.xafter(start - length, count=600, inc=True):
            if moment >= end:
                break
            key = moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            if key in skipped or moment + length <= start:
                continue
            found.append({**row, "id": occurrence_id(row["id"], moment), "series_id": row["id"],
                          "starts_at": moment.isoformat(), "ends_at": (moment + length).isoformat()})
    return found


def check_recurrence(lines: list[str] | None, start_iso: str):
    """Reject a repeat rule Lately can't follow, before it is saved."""
    try:
        for line in lines or []:
            rrulestr(_until_in_utc(line.removeprefix("RRULE:")), dtstart=datetime.fromisoformat(start_iso).astimezone(timezone.utc))
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="Lately couldn't follow that repeat rule.") from exc


async def all_rows(user: AuthUser, table: str, params: dict) -> list[dict]:
    """Every matching row. Supabase returns at most 1,000 at a time."""
    rows, size = [], 1000
    while True:
        page = await rest(user, "GET", table, params={**params, "limit": str(size), "offset": str(len(rows))}) or []
        rows.extend(page)
        if len(page) < size:
            return rows


async def list_store_events(user: AuthUser, start_iso: str, end_iso: str, calendar_ids: list[str] | None = None) -> list[dict]:
    params = {
        "user_id": f"eq.{user.id}", "select": "*", "order": "starts_at.asc,id.asc",
        "starts_at": f"lt.{end_iso}", "status": "neq.cancelled",
    }
    if calendar_ids is not None:
        if not calendar_ids:
            return []
        params["calendar_id"] = f"in.({','.join(calendar_ids)})"
    rows = await all_rows(user, "events", {**params, "ends_at": f"gt.{start_iso}", "recurrence": "is.null"})
    start, end = datetime.fromisoformat(start_iso), datetime.fromisoformat(end_iso)
    for series in await all_rows(user, "events", {**params, "recurrence": "not.is.null"}):
        rows.extend(expand(series, start, end))
    return rows


async def get_store_event(user: AuthUser, event_id: str) -> dict:
    rows = await rest(user, "GET", "events", params={"id": f"eq.{event_id}", "user_id": f"eq.{user.id}", "select": "*"})
    if not rows:
        raise HTTPException(status_code=404, detail="That event is gone.")
    return rows[0]


async def split_occurrence(user: AuthUser, series: dict, moment: datetime, changes: dict, actor: str = "user") -> tuple[dict, dict]:
    """Change one meeting of a repeating Lately event: skip it in the series and
    keep it as an event of its own. One Undo puts both back."""
    line = skip_line(moment)
    await rest(user, "PATCH", "events", params={"id": f'eq.{series["id"]}', "user_id": f"eq.{user.id}"},
               payload={"recurrence": [*(series.get("recurrence") or []), line]})
    length = datetime.fromisoformat(series["ends_at"]) - datetime.fromisoformat(series["starts_at"])
    values = {k: series.get(k) for k in ("calendar_id", "title", "description", "location", "all_day", "timezone", "origin", "origin_note")}
    values.update({"starts_at": moment.isoformat(), "ends_at": (moment + length).isoformat(), **changes})
    rows = await rest(user, "POST", "events", prefer="return=representation", payload={**values, "user_id": user.id})
    event = rows[0]
    action = await log_action(user, actor, "create", "event", event["id"], f'Changed "{event["title"]}"',
                              after={**event, "series": {"id": series["id"], "line": line}})
    return event, action


async def create_store_event(user: AuthUser, values: dict, actor: str = "user") -> tuple[dict, dict]:
    rows = await rest(user, "POST", "events", prefer="return=representation",
                      payload={**_only(values, EVENT_FIELDS), "user_id": user.id})
    event = rows[0]
    action = await log_action(user, actor, "create", "event", event["id"], f'Added "{event["title"]}"', after=event)
    return event, action


async def link_google_copy(user: AuthUser, event: dict, action_id: str, ref: dict):
    """Let the Undo of a new event remove its Google copy too."""
    await rest(user, "PATCH", "action_log", params={"id": f"eq.{action_id}", "user_id": f"eq.{user.id}"},
               payload={"after": {**event, "google": ref}})


async def update_store_event(user: AuthUser, event_id: str, changes: dict, actor: str = "user") -> tuple[dict, dict]:
    before = await get_store_event(user, event_id)
    rows = await rest(user, "PATCH", "events", prefer="return=representation",
                      params={"id": f"eq.{event_id}", "user_id": f"eq.{user.id}"}, payload=_only(changes, EVENT_FIELDS))
    event = rows[0]
    action = await log_action(user, actor, "update", "event", event_id, f'Changed "{event["title"]}"', before=before, after=event)
    return event, action


async def delete_store_event(user: AuthUser, event_id: str, actor: str = "user") -> dict:
    before = await get_store_event(user, event_id)
    await rest(user, "DELETE", "events", params={"id": f"eq.{event_id}", "user_id": f"eq.{user.id}"})
    return await log_action(user, actor, "delete", "event", event_id, f'Deleted "{before["title"]}"', before=before)


# ---------------------------------------------------------------------------
# Inbox
# ---------------------------------------------------------------------------

async def list_inbox(user: AuthUser, status: str = "pending") -> list[dict]:
    return await rest(user, "GET", "inbox_items", params={
        "user_id": f"eq.{user.id}", "status": f"eq.{status}", "select": "*", "order": "created_at.desc",
    }) or []


async def get_inbox_item(user: AuthUser, item_id: str) -> dict:
    rows = await rest(user, "GET", "inbox_items", params={"id": f"eq.{item_id}", "user_id": f"eq.{user.id}", "select": "*"})
    if not rows:
        raise HTTPException(status_code=404, detail="That inbox item is gone.")
    return rows[0]


async def create_inbox_item(user: AuthUser, kind: str, title: str, body: str = "", payload: dict | None = None,
                            task_id: str | None = None, event_id: str | None = None) -> dict:
    rows = await rest(user, "POST", "inbox_items", prefer="return=representation", payload={
        "user_id": user.id, "kind": kind, "title": title, "body": body, "payload": payload or {},
        "task_id": task_id, "event_id": event_id,
    })
    return rows[0]


async def resolve_inbox_item(user: AuthUser, item_id: str, status: str) -> dict:
    rows = await rest(user, "PATCH", "inbox_items", prefer="return=representation",
                      params={"id": f"eq.{item_id}", "user_id": f"eq.{user.id}"},
                      payload={"status": status, "resolved_at": now_iso()})
    return rows[0]


# ---------------------------------------------------------------------------
# What Nico knows
# ---------------------------------------------------------------------------

def fact_id(fact: str) -> str:
    return hashlib.sha256(fact.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Push tokens
# ---------------------------------------------------------------------------

async def save_push_token(user: AuthUser, token: str, platform: str):
    # A phone belongs to whoever signed in last. Row security hides another
    # person's row, so clearing it takes the backend key.
    await admin_rest("DELETE", "push_tokens", params={"token": f"eq.{token}", "user_id": f"neq.{user.id}"})
    await rest(user, "POST", "push_tokens", params={"on_conflict": "token"},
               prefer="resolution=merge-duplicates", payload={"user_id": user.id, "token": token, "platform": platform})


async def delete_push_token(user: AuthUser, token: str):
    await rest(user, "DELETE", "push_tokens", params={"token": f"eq.{token}", "user_id": f"eq.{user.id}"})


async def forget_push_token(token: str):
    """Expo says this phone no longer has Lately."""
    await admin_rest("DELETE", "push_tokens", params={"token": f"eq.{token}"})
