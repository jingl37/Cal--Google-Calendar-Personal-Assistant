"""What Dado knows: remembered facts and noticed habits, each one forgettable."""

from fastapi import APIRouter, Depends, HTTPException

import habits
import store
from config import DEFAULT_TIMEZONE
from deps import any_calendar_user
from routes.common import zone_for
from supabase_store import AuthUser, current_user, get_profile, save_profile

router = APIRouter()


@router.get("/api/memory")
async def get_memory(timezone: str = DEFAULT_TIMEZONE, user: AuthUser = Depends(any_calendar_user)):
    zone_for(timezone)
    try:
        noticed = await habits.habits_of(user, timezone, fresh=True)
    except HTTPException:
        noticed = []  # a calendar is out of reach; the facts still show
    facts = (await get_profile(user)).get("facts") or []
    return [
        *({"id": h["id"], "fact": h["text"], "kind": "habit", "source": None, "created_at": None} for h in noticed),
        *({"id": store.fact_id(fact), "fact": fact, "kind": "fact", "source": None, "created_at": None} for fact in reversed(facts)),
    ]


@router.delete("/api/memory/{fact_id}")
async def forget(fact_id: str, user: AuthUser = Depends(current_user)):
    if fact_id.startswith("habit-"):
        action = await habits.forget(user, {"id": fact_id[:64]})
        return {"forgotten": True, "action_id": action["id"]}
    facts = (await get_profile(user)).get("facts") or []
    kept = [fact for fact in facts if store.fact_id(fact) != fact_id]
    if len(kept) == len(facts):
        raise HTTPException(status_code=404, detail="Dado already forgot that.")
    await save_profile(user, {"facts": kept})
    return {"forgotten": True, "action_id": None}
