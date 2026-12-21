"""Tasks live in Cal only, with an evening "Did you finish?" check-in."""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import store
from config import DEFAULT_TIMEZONE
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


@router.post("/api/tasks")
async def create_task(input_data: TaskInput, user: AuthUser = Depends(current_user)):
    task, action = await store.create_task(user, input_data.model_dump())
    return {"task": task_item(task), "action_id": action["id"]}


@router.patch("/api/tasks/{task_id}")
async def update_task(task_id: str, input_data: TaskPatch, user: AuthUser = Depends(current_user)):
    changes = input_data.model_dump(exclude_unset=True)
    summary = None
    if changes.get("status") == "done":
        changes["completed_at"] = store.now_iso()
        summary = "Checked off a task"
    elif changes.get("status") == "open":
        changes["completed_at"] = None
    task, action = await store.update_task(user, task_id, changes, summary=summary)
    return {"task": task_item(task), "action_id": action["id"]}


@router.delete("/api/tasks/{task_id}")
async def delete_task(task_id: str, user: AuthUser = Depends(current_user)):
    action = await store.delete_task(user, task_id)
    return {"deleted": True, "action_id": action["id"]}


def tomorrow_same_time(due_at: str | None, timezone: str) -> str:
    zone = zone_for(timezone)
    if due_at:
        return (datetime.fromisoformat(due_at) + timedelta(days=1)).isoformat()
    tomorrow = datetime.now(zone).date() + timedelta(days=1)
    return datetime(tomorrow.year, tomorrow.month, tomorrow.day, 23, 59, tzinfo=zone).isoformat()


@router.post("/api/tasks/check-in")
async def evening_check_in(input_data: CheckInInput, user: AuthUser = Depends(current_user)):
    """The evening check-in: mark what got done, move the rest to tomorrow."""
    if set(input_data.done) & set(input_data.roll):
        raise HTTPException(status_code=400, detail="A task can't be both done and moved.")
    action_ids = []
    for task_id in input_data.done:
        _, action = await store.update_task(user, task_id, {"status": "done", "completed_at": store.now_iso()},
                                            summary="Checked off a task")
        action_ids.append(action["id"])
    for task_id in input_data.roll:
        task = await store.get_task(user, task_id)
        _, action = await store.update_task(user, task_id, {
            "due_at": tomorrow_same_time(task.get("due_at"), input_data.timezone),
            "rolled_over_count": (task.get("rolled_over_count") or 0) + 1,
        }, summary=f'Moved "{task["title"]}" to tomorrow')
        action_ids.append(action["id"])
    return {"action_ids": action_ids}
