"""What Dado knows: the remembered facts, each one forgettable."""

from fastapi import APIRouter, Depends, HTTPException

import store
from supabase_store import AuthUser, current_user, get_profile, save_profile

router = APIRouter()


@router.get("/api/memory")
async def get_memory(user: AuthUser = Depends(current_user)):
    # Facts are kept as plain sentences, so there is no source or date to show yet.
    facts = (await get_profile(user)).get("facts") or []
    return [{"id": store.fact_id(fact), "fact": fact, "source": None, "created_at": None} for fact in reversed(facts)]


@router.delete("/api/memory/{fact_id}")
async def forget(fact_id: str, user: AuthUser = Depends(current_user)):
    facts = (await get_profile(user)).get("facts") or []
    kept = [fact for fact in facts if store.fact_id(fact) != fact_id]
    if len(kept) == len(facts):
        raise HTTPException(status_code=404, detail="Dado already forgot that.")
    await save_profile(user, {"facts": kept})
    return {"forgotten": True}
