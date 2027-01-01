"""Time blocking: put work for a to-do on the calendar before it's due.

A to-do the person committed to gets its time blocked on
its own, with Undo. When the deadline is at risk (due within 48 hours, or not
all of the work fits), Lately asks first with a card.

Each block is a normal event. Its `link_group` is the to-do's id, and a Google
copy carries that id too, so blocks can always be found again.
"""

import logging
from datetime import datetime, time, timedelta, timezone as tz

from fastapi import HTTPException

import habits
import proactive
import store
from accounts import list_calendars
from alerts import risk_key, with_waiting_changes
from guardrails import preference_warnings
from routes.common import zone_for
from routes.events import CAL_ACCOUNT, NewEventInput, agenda_items, create_event_everywhere, drop_event, load_user_facts
from supabase_store import AuthUser, rest

log = logging.getLogger("lately.planner")

LOOK_AHEAD = timedelta(days=14)


def nothing() -> dict:
    return {"entries": [], "blocks": [], "freed": 0, "ask": None, "note": None}


# ---------------------------------------------------------------------------
# Finding and freeing blocks
# ---------------------------------------------------------------------------

async def blocks_of(user: AuthUser, task_id: str) -> list[dict]:
    return await rest(user, "GET", "events", params={
        "user_id": f"eq.{user.id}", "link_group": f"eq.{task_id}", "origin": "eq.block",
        "status": "neq.cancelled", "select": "*", "order": "starts_at.asc"}) or []


def _starts(row: dict) -> datetime:
    return datetime.fromisoformat(row["starts_at"])


def _ends(row: dict) -> datetime:
    return datetime.fromisoformat(row["ends_at"])


def _minutes(rows: list[dict]) -> int:
    return round(sum((_ends(r) - _starts(r)).total_seconds() for r in rows) / 60)


async def free(user: AuthUser, task_id: str, now: datetime, actor: str = "user") -> list[dict]:
    """Take a to-do's coming blocks off the calendar. Past ones stay as a record."""
    coming = [row for row in await blocks_of(user, task_id) if _starts(row) > now]
    if not coming:
        return []
    calendars, entries = {c["id"]: c for c in await list_calendars(user)}, []
    for row in coming:
        calendar = calendars.get(row["calendar_id"]) or {}
        try:
            if row.get("external_id") and calendar.get("account_id"):
                entries += await drop_event(user, row["external_id"], calendar["external_id"], calendar["account_id"], actor=actor)
            else:
                entries += await drop_event(user, row["id"], account_id=CAL_ACCOUNT, actor=actor)
        except HTTPException as exc:
            # Google is out of reach: the block stays, and the to-do is still saved.
            log.warning("Couldn't free a block: %s", exc.detail)
    return entries


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------

def _due(task: dict, now: datetime, timezone: str) -> datetime:
    return proactive.parse(task["due_at"], zone_for(timezone)) if task.get("due_at") else now + timedelta(days=7)


async def busy_items(user: AuthUser, now: datetime, until: datetime, timezone: str, without: set[str] = frozenset()) -> list[dict]:
    zone = zone_for(timezone)
    start = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    items = await agenda_items(user, start, max(until, now) + timedelta(days=1), timezone)
    items = with_waiting_changes(items, await store.list_inbox(user))
    return [i for i in items if i["id"] not in without]


async def _propose(user: AuthUser, task: dict, minutes: int, now: datetime, timezone: str, coming: list[dict]) -> dict:
    """The best blocks for this work, as a risk the person can be asked about."""
    profile = await load_user_facts(user)
    until = min(_due(task, now, timezone), now + LOOK_AHEAD)
    replaced = {key for row in coming for key in (row["id"], row.get("external_id")) if key}
    items = await busy_items(user, now, until, timezone, replaced)
    first, last = proactive.work_hours(profile)
    if first < time(9) and preference_warnings("2026-01-01T08:00:00", "2026-01-01T08:30:00"):
        first = time(9)  # they told Lately they avoid early mornings
    # Leave the usual gym hour alone, unless the work doesn't fit without it.
    usual = habits.usual_times(await habits.habits_or_none(user, timezone), now, until, timezone)
    blocks = proactive.plan_blocks(minutes, [*items, *usual], now, until, timezone, (first, last))
    if usual and proactive.planned_minutes(blocks) < minutes:
        blocks = proactive.plan_blocks(minutes, items, now, until, timezone, (first, last))
    return {"task": task, "minutes": minutes, "proposed_blocks": blocks}


async def _ask(user: AuthUser, risk: dict, timezone: str) -> dict:
    """The "Block this time?" card, new or brought up to date."""
    task, key = risk["task"], risk_key(risk)
    title, body = proactive.risk_text(risk, timezone)
    payload = {"key": key, "task_id": task["id"], "proposed_blocks": risk["proposed_blocks"], "minutes": risk["minutes"],
               "timezone": timezone, "in_app": True}
    waiting = next((c for c in await store.list_inbox(user)
                    if c["kind"] == "deadline_risk" and (c.get("payload") or {}).get("task_id") == task["id"]), None)
    if not waiting:
        return await store.create_inbox_item(user, "deadline_risk", title, body, payload, task_id=task["id"])
    rows = await rest(user, "PATCH", "inbox_items", prefer="return=representation",
                      params={"id": f'eq.{waiting["id"]}', "user_id": f"eq.{user.id}"},
                      payload={"title": title, "body": body, "payload": payload})
    return rows[0]


async def _book(user: AuthUser, task: dict, blocks: list[dict], timezone: str, actor: str) -> list[dict]:
    entries, first = [], None
    for number, block in enumerate(blocks, 1):
        part = f" ({number} of {len(blocks)})" if len(blocks) > 1 else ""
        result = await create_event_everywhere(user, NewEventInput(
            title=f'Work on: {task["title"]}{part}'[:300], start=block["start"], end=block["end"], timezone=timezone,
        ), origin="block", origin_note="Time blocked for a to-do", actor=actor, link_group=task["id"])
        entries += result["entries"]
        first = first or result["event_id"]
    await rest(user, "PATCH", "tasks", params={"id": f'eq.{task["id"]}', "user_id": f"eq.{user.id}"},
               payload={"block_event_id": first, "committed": True})
    for card in await store.list_inbox(user):
        if card["kind"] == "deadline_risk" and (card.get("payload") or {}).get("task_id") == task["id"]:
            await store.resolve_inbox_item(user, card["id"], "accepted")
    return entries


async def plan(user: AuthUser, task: dict, timezone: str, now: datetime | None = None, actor: str = "user", agreed: bool = False) -> dict:
    """Block time for a to-do, or ask. `agreed` means the person asked for exactly this."""
    now = now or datetime.now(tz.utc)
    result, due = nothing(), _due(task, now, timezone)
    rows = await blocks_of(user, task["id"])
    coming = [r for r in rows if _starts(r) > now]
    worked = _minutes([r for r in rows if _ends(r) <= now])
    wanted = (task.get("estimate_minutes") or proactive.DEFAULT_TASK_MINUTES) - worked
    if wanted <= 0:
        result["entries"] = await free(user, task["id"], now, actor)
        return result
    # Compared after the same rounding the plan uses.
    if coming and _minutes(coming) == proactive.rounded(wanted) and all(_ends(r) <= due for r in coming):
        return result
    risk = await _propose(user, task, wanted, now, timezone, coming)
    blocks = risk["proposed_blocks"]
    fits = proactive.planned_minutes(blocks) >= wanted
    if not blocks or (not agreed and (not fits or due - now <= proactive.DEADLINE_WINDOW)):
        result["ask"] = await _ask(user, risk, timezone)
        return result
    result["entries"] = await free(user, task["id"], now, actor)
    result["entries"] += await _book(user, task, blocks, timezone, actor)
    result["blocks"] = blocks
    if not fits:
        result["note"] = f"Only {proactive.length_label(proactive.planned_minutes(blocks))} of {proactive.length_label(wanted)} fits before it's due."
    return result


async def accept(user: AuthUser, payload: dict) -> dict:
    """The person said yes to a card. If its times are gone, offer new ones instead."""
    now, timezone = datetime.now(tz.utc), payload.get("timezone") or "UTC"
    old = payload.get("proposed_block")  # cards from before work was split
    blocks = payload.get("proposed_blocks") or ([old] if old else [])
    if not blocks:
        return nothing()
    task = await store.get_task(user, payload["task_id"])
    if task["status"] != "open":
        return nothing()
    zone = zone_for(timezone)
    coming = [r for r in await blocks_of(user, task["id"]) if _starts(r) > now]
    replaced = {key for row in coming for key in (row["id"], row.get("external_id")) if key}
    busy = proactive.timed(await busy_items(user, now, proactive.parse(blocks[-1]["end"], zone), timezone, replaced), zone)
    spans = [(proactive.parse(b["start"], zone), proactive.parse(b["end"], zone)) for b in blocks]
    if any(start < now or any(s < end and start < e for s, e, _ in busy) for start, end in spans):
        minutes = payload.get("minutes") or proactive.planned_minutes(blocks)
        risk = await _propose(user, task, minutes, now, timezone, coming)
        await _ask(user, risk, timezone)
        raise HTTPException(status_code=409, detail="That time isn't free anymore. " + proactive.risk_text(risk, timezone)[1])
    entries = await free(user, task["id"], now)
    entries += await _book(user, task, blocks, timezone, "user")
    return {**nothing(), "entries": entries, "blocks": blocks}


async def settle(user: AuthUser, before: dict | None, after: dict | None, timezone: str, now: datetime | None = None,
                 actor: str = "user") -> dict:
    """Keep blocks right after a to-do was added, changed, finished or deleted."""
    now, task = now or datetime.now(tz.utc), after or before
    result = nothing()
    try:
        if not after or after["status"] != "open" or (before and before["committed"] and not after["committed"]):
            if before and (before.get("block_event_id") or before["committed"]):
                result["entries"] = await free(user, task["id"], now, actor)
                result["freed"] = len(result["entries"])
            if after and after["status"] == "open" and after.get("block_event_id"):
                await _unlink(user, task["id"])
            return result
        changed = not before or before["status"] != "open" or any(
            before.get(k) != after.get(k) for k in ("committed", "due_at", "estimate_minutes"))
        if after["committed"] and changed:
            result = await plan(user, after, timezone, now, actor)
        if changed and after.get("block_event_id") and not result["blocks"]:
            if not any(_starts(r) > now for r in await blocks_of(user, task["id"])):
                await _unlink(user, task["id"])  # its time has passed, so it can be at risk again
    except HTTPException as exc:
        # The to-do itself is saved. Blocking can be tried again.
        log.warning("Couldn't block time: %s", exc.detail)
        result["note"] = "I saved it, but couldn't block time for it. Try again in a moment."
    return result


async def _unlink(user: AuthUser, task_id: str):
    await rest(user, "PATCH", "tasks", params={"id": f"eq.{task_id}", "user_id": f"eq.{user.id}"}, payload={"block_event_id": None})


def public(result: dict) -> dict:
    """What the app needs to show about it."""
    ask = result["ask"]
    return {"blocks": result["blocks"], "freed": result["freed"], "note": result["note"],
            "ask": ask and {"id": ask["id"], "title": ask["title"], "body": ask["body"],
                            "can_block": bool(ask["payload"]["proposed_blocks"])}}
