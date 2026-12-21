"""Cal's own store: tasks, Cal-only events, inbox items and the action log.

Every write that a person would want to take back goes through `log_action`,
and `undo_action` reverses it. Rows are read and written as the signed-in
user, so row-level security stays the final ownership check.
"""

from datetime import datetime, timezone

from fastapi import HTTPException
from googleapiclient.errors import HttpError
from starlette.concurrency import run_in_threadpool

from calendar_assist import ACTION_SINK, get_calendar_service
from supabase_store import AuthUser, rest

TASK_FIELDS = ("title", "notes", "due_at", "estimate_minutes", "status", "committed", "remind_at",
               "completed_at", "rolled_over_count", "origin", "origin_note", "block_event_id")
EVENT_FIELDS = ("calendar_id", "title", "description", "location", "starts_at", "ends_at", "all_day",
                "timezone", "status", "origin", "origin_note", "link_group")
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
    for item in sink or []:
        saved.append(await log_action(user, actor, item["action"], item["target_type"], item["target_id"],
                                      item["summary"], item.get("before"), item.get("after"), item.get("target_ref")))
    ACTION_SINK.set(None)
    return saved


async def list_actions(user: AuthUser, limit: int = 20) -> list[dict]:
    return await rest(user, "GET", "action_log", params={
        "user_id": f"eq.{user.id}", "select": "id,actor,action,target_type,summary,created_at,undone_at",
        "order": "created_at.desc", "limit": str(limit),
    }) or []


async def undo_action(user: AuthUser, action_id: str) -> dict:
    rows = await rest(user, "GET", "action_log", params={"id": f"eq.{action_id}", "user_id": f"eq.{user.id}", "select": "*"})
    if not rows:
        raise HTTPException(status_code=404, detail="Nothing to undo there.")
    entry = rows[0]
    if entry.get("undone_at"):
        raise HTTPException(status_code=409, detail="That was already undone.")

    kind, action = entry["target_type"], entry["action"]
    if kind in ("task", "event"):
        await _undo_store(user, "tasks" if kind == "task" else "events", action, entry)
    elif kind == "google_event":
        await _undo_google(entry)
    else:
        raise HTTPException(status_code=400, detail="Cal can't undo that kind of change yet.")

    await rest(user, "PATCH", "action_log", params={"id": f"eq.{action_id}"}, payload={"undone_at": now_iso()})
    return {"undone": True, "summary": entry["summary"]}


async def _undo_store(user: AuthUser, table: str, action: str, entry: dict):
    target = {"id": f"eq.{entry['target_id']}", "user_id": f"eq.{user.id}"}
    if action == "create":
        google = (entry.get("after") or {}).get("google")
        if google:
            # The event was also copied to Google; take that copy back too.
            await _undo_google({"action": "create", "target_id": google["event_id"], "target_ref": google})
        await rest(user, "DELETE", table, params=target)
    elif action == "update":
        fields = TASK_FIELDS if table == "tasks" else EVENT_FIELDS
        await rest(user, "PATCH", table, params=target, payload=_only(entry["before"] or {}, fields))
    elif action == "delete":
        await rest(user, "POST", table, payload=entry["before"])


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
            events.patch(calendarId=calendar_id, eventId=event_id, body=body).execute()
        elif entry["action"] == "delete":
            body = {k: v for k, v in (entry["before"] or {}).items() if k not in GOOGLE_READ_ONLY}
            events.insert(calendarId=calendar_id, body=body).execute()

    try:
        await run_in_threadpool(run)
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
# Cal-only events
# ---------------------------------------------------------------------------

async def list_store_events(user: AuthUser, start_iso: str, end_iso: str, calendar_ids: list[str] | None = None) -> list[dict]:
    params = {
        "user_id": f"eq.{user.id}", "select": "*", "order": "starts_at.asc",
        "starts_at": f"lt.{end_iso}", "ends_at": f"gt.{start_iso}", "status": "neq.cancelled",
    }
    if calendar_ids is not None:
        if not calendar_ids:
            return []
        params["calendar_id"] = f"in.({','.join(calendar_ids)})"
    return await rest(user, "GET", "events", params=params) or []


async def get_store_event(user: AuthUser, event_id: str) -> dict:
    rows = await rest(user, "GET", "events", params={"id": f"eq.{event_id}", "user_id": f"eq.{user.id}", "select": "*"})
    if not rows:
        raise HTTPException(status_code=404, detail="That event is gone.")
    return rows[0]


async def create_store_event(user: AuthUser, values: dict, actor: str = "user") -> tuple[dict, dict]:
    rows = await rest(user, "POST", "events", prefer="return=representation",
                      payload={**_only(values, EVENT_FIELDS), "user_id": user.id})
    event = rows[0]
    action = await log_action(user, actor, "create", "event", event["id"], f'Added "{event["title"]}"', after=event)
    return event, action


async def link_google_copy(user: AuthUser, event_id: str, action_id: str, google_event_id: str, ref: dict):
    """Mark a Cal event as mirrored on Google, and let its Undo remove both."""
    rows = await rest(user, "PATCH", "events", prefer="return=representation",
                      params={"id": f"eq.{event_id}", "user_id": f"eq.{user.id}"}, payload={"external_id": google_event_id})
    await rest(user, "PATCH", "action_log", params={"id": f"eq.{action_id}"},
               payload={"after": {**rows[0], "google": ref}})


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
# Push tokens
# ---------------------------------------------------------------------------

async def save_push_token(user: AuthUser, token: str, platform: str):
    await rest(user, "POST", "push_tokens", params={"on_conflict": "token"},
               prefer="resolution=merge-duplicates", payload={"user_id": user.id, "token": token, "platform": platform})
