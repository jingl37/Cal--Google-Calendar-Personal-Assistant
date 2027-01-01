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
from routes.conversations import get_or_create_conversation
from routes.events import load_user_facts
from supabase_store import AuthUser, current_user, save_conversation

router = APIRouter()
log = logging.getLogger("lately.ideas")


class IdeasInput(BaseModel):
    timezone: str = DEFAULT_TIMEZONE
    # Titles already on screen, so "Show me others" brings new ones.
    seen: list[str] = Field(default_factory=list, max_length=30)
    # Asked from the chat: the answer joins that conversation, so "add the first one" works.
    chat: bool = False
    conversation_id: str | None = None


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
        return await _in_chat(user, input_data, result)
    try:
        result["ideas"] = await run_in_threadpool(
            ideas.ask, slots, facts, [h["text"] for h in noticed], [title[:80] for title in input_data.seen])
    except Exception as exc:  # the reason may quote what Nico knows, so it isn't passed on
        log.warning("Couldn't get ideas: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="I couldn't think of anything just now. Try again in a moment.") from exc
    return await _in_chat(user, input_data, result)


async def _in_chat(user: AuthUser, input_data: IdeasInput, result: dict) -> dict:
    """Add what Nico says about the ideas, and keep it in the conversation."""
    if not input_data.chat:
        return result
    found, zone = result["ideas"], zone_for(input_data.timezone)
    says = ("Here's what I'd do with your free time." if found else "I've got nothing new right now. Ask me again later."
            if result["free"] else "Your week is full, so there's no room for one right now.")

    def line(idea: dict) -> str:
        start, end = (datetime.fromisoformat(idea[side]).astimezone(zone) for side in ("start", "end"))
        return f'{idea["title"]} ({start:%a %Y-%m-%d %H:%M} to {end:%H:%M})'
    conversation = await get_or_create_conversation(user, input_data.conversation_id, "Fun ideas")
    now = datetime.now().isoformat()
    conversation["messages"] += [
        {"role": "user", "text": "Fun ideas", "created_at": now},
        {"role": "bot", "text": " ".join([says, "; ".join(map(line, found))]).strip(), "created_at": now}]
    await save_conversation(user, conversation)
    return {**result, "response": says, "conversation_id": conversation["id"]}


@router.post("/api/ideas/turn-down")
async def turn_down(input_data: TurnDownInput, user: AuthUser = Depends(current_user)):
    await ideas.turn_down(user, input_data.title)
    return {"saved": True}
