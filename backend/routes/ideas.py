"""Ideas for free time: ask for some, or say one isn't for you."""

import logging
from datetime import datetime, timezone as tz

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import habits
import ideas
from config import DEFAULT_TIMEZONE
from deps import any_calendar_user
from routes.common import zone_for
from routes.events import load_user_facts
from supabase_store import AuthUser, current_user

router = APIRouter()
log = logging.getLogger("cal.ideas")


class IdeasInput(BaseModel):
    timezone: str = DEFAULT_TIMEZONE
    # Titles already on screen, so "Show me others" brings new ones.
    seen: list[str] = Field(default_factory=list, max_length=30)


class TurnDownInput(BaseModel):
    title: str = Field(min_length=1, max_length=80)


@router.post("/api/ideas")
async def get_ideas(input_data: IdeasInput, user: AuthUser = Depends(any_calendar_user)):
    zone_for(input_data.timezone)
    profile = await load_user_facts(user)
    noticed = await habits.habits_or_none(user, input_data.timezone)
    slots = await ideas.slots_for(user, profile, noticed, datetime.now(tz.utc), input_data.timezone)
    facts = profile.get("facts") or []
    result = {"ideas": [], "free": bool(slots), "knows_you": bool(facts or noticed)}
    if not slots:
        return result
    try:
        result["ideas"] = await run_in_threadpool(
            ideas.ask, slots, facts, [h["text"] for h in noticed], [title[:80] for title in input_data.seen])
    except Exception as exc:  # the reason may quote what Dado knows, so it isn't passed on
        log.warning("Couldn't get ideas: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="I couldn't think of anything just now. Try again in a moment.") from exc
    return result


@router.post("/api/ideas/turn-down")
async def turn_down(input_data: TurnDownInput, user: AuthUser = Depends(current_user)):
    await ideas.turn_down(user, input_data.title)
    return {"saved": True}
