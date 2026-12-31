"""Undo for anything the user or the agent changed."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends

import planner
import store
from deps import any_calendar_user
from supabase_store import AuthUser, current_user

router = APIRouter()


@router.get("/api/actions")
async def recent_actions(limit: int = 20, user: AuthUser = Depends(current_user)):
    return {"actions": await store.list_actions(user, min(max(limit, 1), 100))}


@router.post("/api/actions/{action_id}/undo")
async def undo(action_id: str, user: AuthUser = Depends(any_calendar_user)):
    done = await store.undo_action(user, action_id)
    if (done["target_type"], done["action"]) == ("task", "create"):
        # Taking back a to-do also gives back the time blocked for it.
        await planner.free(user, done["target_id"], datetime.now(timezone.utc))
    return {"undone": True, "summary": done["summary"]}
