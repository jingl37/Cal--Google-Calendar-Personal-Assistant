"""The Inbox: things Cal caught or noticed, waiting for a yes or no."""

from fastapi import APIRouter, Depends, HTTPException

import store
from config import DEFAULT_TIMEZONE
from deps import any_calendar_user
from routes.events import NewEventInput, create_event_everywhere
from supabase_store import AuthUser, current_user

router = APIRouter()


@router.get("/api/inbox")
async def get_inbox(user: AuthUser = Depends(current_user)):
    return {"items": await store.list_inbox(user)}


@router.post("/api/inbox/{item_id}/accept")
async def accept(item_id: str, user: AuthUser = Depends(any_calendar_user)):
    item = await store.get_inbox_item(user, item_id)
    if item["status"] != "pending":
        raise HTTPException(status_code=409, detail="That was already handled.")
    payload, result = item.get("payload") or {}, {}

    if item["kind"] == "proposed_event":
        result = await create_event_everywhere(user, NewEventInput(
            title=payload["title"], start=payload["start"], end=payload["end"],
            location=payload.get("location", ""), description=payload.get("description", ""),
            timezone=payload.get("timezone", DEFAULT_TIMEZONE), all_day=payload.get("all_day", False),
        ), origin=payload.get("origin", "message"), origin_note=payload.get("origin_note", ""))
    elif item["kind"] == "proposed_task":
        task, action = await store.create_task(user, {**payload, "origin": payload.get("origin", "message")})
        result = {"task_id": task["id"], "action_id": action["id"]}
    elif item["kind"] == "deadline_risk":
        block = payload.get("proposed_block")
        if not block:
            raise HTTPException(status_code=409, detail="There's no free time left before this is due. Try moving something.")
        task = await store.get_task(user, payload["task_id"])
        result = await create_event_everywhere(user, NewEventInput(
            title=f"Work on: {task['title']}", start=block["start"], end=block["end"],
            timezone=payload.get("timezone", DEFAULT_TIMEZONE),
        ), origin="block", origin_note="Time blocked for a deadline")
        await store.update_task(user, task["id"], {"block_event_id": result["event_id"]},
                                summary=f'Blocked time for "{task["title"]}"')
    # conflict and outside_change need no write here (outside changes arrive with sync).

    await store.resolve_inbox_item(user, item_id, "accepted")
    return {"accepted": True, **result}


@router.post("/api/inbox/{item_id}/dismiss")
async def dismiss(item_id: str, user: AuthUser = Depends(current_user)):
    await store.get_inbox_item(user, item_id)
    await store.resolve_inbox_item(user, item_id, "dismissed")
    return {"dismissed": True}
