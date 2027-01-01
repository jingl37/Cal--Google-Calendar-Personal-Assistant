"""Tasks live in Lately only, with an evening "Did you finish?" check-in."""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import planner
import store
from config import DEFAULT_TIMEZONE
from deps import any_calendar_user
from routes.common import task_item, zone_for
from supabase_store import AuthUser, current_user

router = APIRouter()


class TaskInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    notes: str = ""
    due_at: str | None = None
    estimate_minutes: int | None = Field(default=None, gt=0, le=24 * 60)
    committed: bool = False
    remind_at: str | None = None


class TaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = None
    due_at: str | None = None
    estimate_minutes: int | None = Field(default=None, gt=0, le=24 * 60)
    committed: bool | None = None
    remind_at: str | None = None
    status: str | None = Field(default=None, pattern="^(open|done|dropped)$")


class CheckInInput(BaseModel):
    done: list[str] = []
    roll: list[str] = []
    timezone: str = DEFAULT_TIMEZONE


@router.get("/api/tasks")
async def get_tasks(status: str | None = "open", user: AuthUser = Depends(current_user)):
    return {"tasks": [task_item(task) for task in await store.list_tasks(user, status=status)]}


def saved(task: dict, action: dict, result: dict) -> dict:
    """Undo ids go oldest first; the app undoes them from the end."""
    return {"task": task_item(task), "action_id": action["id"],
            "action_ids": [action["id"], *(entry["id"] for entry in result["entries"])], **planner.public(result)}


@router.post("/api/tasks")
async def create_task(input_data: TaskInput, timezone: str = DEFAULT_TIMEZONE, user: AuthUser = Depends(any_calendar_user)):
    """Add a to-do. A committed one gets time on the calendar, or an `ask` card."""
    zone_for(timezone)
    task, action = await store.create_task(user, input_data.model_dump())
    result = await planner.settle(user, None, task, timezone)
    return saved(await store.get_task(user, task["id"]), action, result)


@router.patch("/api/tasks/{task_id}")
async def update_task(task_id: str, input_data: TaskPatch, timezone: str = DEFAULT_TIMEZONE,
                      user: AuthUser = Depends(any_calendar_user)):
    zone_for(timezone)
    changes = input_data.model_dump(exclude_unset=True)
    summary = None
    if changes.get("status") == "done":
        changes["completed_at"] = store.now_iso()
        summary = "Checked off a task"
    elif changes.get("status") == "open":
        changes["completed_at"] = None
    before = await store.get_task(user, task_id)
    task, action = await store.update_task(user, task_id, changes, summary=summary)
    result = await planner.settle(user, before, task, timezone)
    return saved(await store.get_task(user, task_id), action, result)


@router.delete("/api/tasks/{task_id}")
async def delete_task(task_id: str, user: AuthUser = Depends(any_calendar_user)):
    before = await store.get_task(user, task_id)
    action = await store.delete_task(user, task_id)
    result = await planner.settle(user, before, None, DEFAULT_TIMEZONE)
    return {"deleted": True, "action_id": action["id"], "action_ids": [action["id"], *(e["id"] for e in result["entries"])]}


def tomorrow_same_time(due_at: str | None, timezone: str) -> str:
    zone = zone_for(timezone)
    if due_at:
        return (datetime.fromisoformat(due_at) + timedelta(days=1)).isoformat()
    tomorrow = datetime.now(zone).date() + timedelta(days=1)
    return datetime(tomorrow.year, tomorrow.month, tomorrow.day, 23, 59, tzinfo=zone).isoformat()


@router.post("/api/tasks/check-in")
async def evening_check_in(input_data: CheckInInput, user: AuthUser = Depends(any_calendar_user)):
    """The evening check-in: mark what got done, move the rest to tomorrow."""
    if set(input_data.done) & set(input_data.roll):
        raise HTTPException(status_code=400, detail="A task can't be both done and moved.")
    action_ids, asks = [], []

    async def change(before: dict, changes: dict, summary: str):
        task, action = await store.update_task(user, before["id"], changes, summary=summary)
        result = await planner.settle(user, before, task, input_data.timezone)
        action_ids.extend([action["id"], *(entry["id"] for entry in result["entries"])])
        if result["ask"]:
            asks.append(result["ask"]["id"])

    for task_id in input_data.done:
        await change(await store.get_task(user, task_id), {"status": "done", "completed_at": store.now_iso()}, "Checked off a task")
    for task_id in input_data.roll:
        task = await store.get_task(user, task_id)
        await change(task, {
            "due_at": tomorrow_same_time(task.get("due_at"), input_data.timezone),
            "rolled_over_count": (task.get("rolled_over_count") or 0) + 1,
        }, f'Moved "{task["title"]}" to tomorrow')
    return {"action_ids": action_ids, "asks": asks}
