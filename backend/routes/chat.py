"""Chat with Cal: a Muse turn that can act on the user's calendars."""

import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import store
from calendar_assist import ACTION_SINK
from calendar_assist import CURRENT_ACCOUNTS
from deps import any_calendar_user
from guardrails import calendar_tools
import llm
from llm import ModelUnavailable, clean_json, run_agent
from routes.conversations import get_or_create_conversation
from routes.events import load_user_facts
from supabase_store import AuthUser, save_conversation as db_save_conversation, save_profile as db_save_profile
from agent_tasks import TASK_SINK, add_task, start_task_sink

router = APIRouter()


VOICES = {
    "cheerful": "Your voice is cheerful and warm, with the odd playful word.",
    "calm": "Your voice is calm and gentle: unhurried, plain and reassuring.",
    "sleepy": "Your voice is sleepy and cozy: soft, slow and a little dreamy, but still clear.",
}
CLASH_WORDS = re.compile(r"overlap|double[- ]book|conflict|clash", re.IGNORECASE)


def change_card(entry: dict) -> dict | None:
    """A chat card for one change Dado made, with its Undo id."""
    after, before = entry.get("after") or {}, entry.get("before") or {}
    event = after or before
    if entry.get("target_type") not in ("google_event", "event") or not event:
        return None
    start, end = event.get("start", {}), event.get("end", {})
    return {
        "kind": "event",
        "action": entry.get("action"),
        "title": event.get("summary") or event.get("title") or "Event",
        "start": start.get("dateTime") or start.get("date") if isinstance(start, dict) else event.get("starts_at"),
        "end": end.get("dateTime") or end.get("date") if isinstance(end, dict) else event.get("ends_at"),
        "action_id": entry["id"],
    }


def reply_mood(reply: str, cards: list[dict]) -> str:
    """How Dado reacts to its own answer: a clash, a happy change or ready."""
    if CLASH_WORDS.search(reply):
        return "clash"
    return "happy" if cards else "ready"


class ChatInput(BaseModel):
    message: str
    conversation_id: str | None = None
    timezone: str = "America/Toronto"
    name: str = "there"


@router.post("/api/chat")
async def chat_with_ai(input_data: ChatInput, user: AuthUser = Depends(any_calendar_user)):
    # Save the user message first so the assistant can use recent chat memory.
    now = datetime.now().isoformat()
    conversation = await get_or_create_conversation(user, input_data.conversation_id, input_data.message)
    conversation_id = conversation["id"]

    conversation["messages"].append({"role": "user", "text": input_data.message, "created_at": now})
    recent_messages = conversation["messages"][-12:]
    context = "\n".join(f"{item['role'].title()}: {item['text']}" for item in recent_messages)
    # Loading the profile also arms the preference guardrails in the calendar tools.
    profile = await load_user_facts(user)
    now_local = datetime.now(ZoneInfo(input_data.timezone))
    today = now_local.strftime("%A, %Y-%m-%d")
    # Without the clock time, "tonight" or "later" cannot be placed relative to
    # now, and Cal answers questions about times that have already passed.
    current_time = now_local.strftime("%-I:%M %p")
    # Give each model request the current conversation and any pending import.
    voice = VOICES.get(profile.get("dado_voice") or "cheerful", VOICES["cheerful"])
    has_google = bool(CURRENT_ACCOUNTS.get())
    calendar_note = ("" if has_google else
                     "Google Calendar is not connected yet, so you can't read or change calendar events. You can still add tasks. "
                     "If they ask about events, tell them to connect Google Calendar from the Me tab.\n")
    instruction = f"""You are Dado, the little calendar-cube character inside the Cal app, and {input_data.name}'s personal calendar assistant.
{voice} Keep replies short: one to three sentences, like a text message. No markdown.
{calendar_note}
Today is {today} and the current local time is {current_time}; their timezone is {input_data.timezone}.
Words like "tonight", "later", "this afternoon" are relative to that current time. If the user asks about a time that has already passed today, say so rather than answering as if it were still upcoming.
You can access their Google Calendar to create, delete, update events and find availability. Always use safe_create_calendar_event to create an event. If it returns needs_confirmation, explain the concern, offer any alternatives, and ask whether the user wants to keep the proposed time anyway. Only call it again with confirmed=true after the user clearly says yes. This applies to overlaps, tight transitions, and preference warnings.
Use the conversation memory below to make advice and planning suggestions personal. If it lacks useful details, offer a simple, practical suggestion instead of inventing facts.
When the user wants to schedule or find time for something, ask focused follow-up questions if necessary: preferred day or deadline, duration, location/travel needs, and any priority or time-of-day preference. Do not ask questions you can answer from their calendar or remembered facts.
For naturally variable plans such as lunch, coffee, errands, or workouts, ask for duration before checking conflicts or creating an event unless the user explicitly supplied one or Cal has a saved duration preference. Do not assume that mentioning a plan automatically means it should be added to Google Calendar; ask whether they want it scheduled when that is unclear.
When the user directly asks you to add, move, change or delete something, do it right away: every change you make can be undone with one tap, so don't ask "are you sure?". Ask first only when (a) the request is vague and you would have to guess what, when or which event, (b) you inferred the plan yourself rather than being asked, (c) it changes many events at once, or (d) it involves other people, such as inviting or messaging them.
Use add_task for to-dos and deadlines that are not appointments (homework, errands, "remember to"). Tasks live in Cal's task list, not on the calendar.
When times are supplied, convert them to ISO 8601. Use {input_data.timezone} unless the user explicitly gives a different IANA timezone.

Recent conversation memory:
{context}

Long-term user profile: {json.dumps(profile)}

Pending class-schedule import, if any:
{json.dumps(conversation.get('pending_schedule', {}))}
If there is a pending class-schedule import, ask for missing term dates or locations. Do not create any imported class events until the user explicitly confirms with a clear instruction such as “add all classes.” Once they confirm and all required dates are known, create every class as a weekly recurring Google Calendar event on each listed day through the term."""
    def ask_cal():
        """Blocking model turn, including any calendar tool calls it makes."""
        return run_agent(instruction, input_data.message, [*calendar_tools, add_task] if has_google else [add_task])

    task_requests = start_task_sink()
    try:
        # The SDK is synchronous and a turn with tool calls can take tens of
        # seconds, which would otherwise stall every other request.
        reply = await run_in_threadpool(ask_cal) or "I couldn't create a response. Please try again."
    except ModelUnavailable as exc:
        await store.flush_recorded_actions(user, ACTION_SINK.get(), "agent")
        # Raw provider JSON is noise to the user; say what happened plainly.
        raise HTTPException(status_code=503, detail="Cal is busy right now. Try again in a moment.") from exc
    except Exception as exc:
        # Anything the agent already changed keeps its Undo entry.
        await store.flush_recorded_actions(user, ACTION_SINK.get(), "agent")
        raise HTTPException(status_code=500, detail=f"Backend Error: {exc}") from exc

    # Record what the agent changed so the app can offer Undo.
    entries = await store.flush_recorded_actions(user, ACTION_SINK.get(), "agent")
    cards = [card for card in (change_card(entry) for entry in entries) if card]
    action_ids = [entry["id"] for entry in entries]
    for values in task_requests:
        task, action = await store.create_task(user, {k: v for k, v in values.items() if v is not None}, actor="agent")
        action_ids.append(action["id"])
        cards.append({"kind": "task", "action": "create", "title": task["title"], "start": task.get("due_at"),
                      "end": None, "action_id": action["id"]})
    TASK_SINK.set(None)

    # Save Cal's reply too, so it is available when the user returns to this chat.
    conversation["messages"].append({"role": "bot", "text": reply, "created_at": datetime.now().isoformat()})
    # Quietly extract durable personal facts after each conversation turn.
    try:
        prompt = f"Extract durable personal facts/preferences from this message only. Return JSON {{\"facts\":[\"...\"]}} and nothing else. Do not include temporary plans, sensitive data, or guesses. Message: {input_data.message}"
        learned = await run_in_threadpool(lambda: llm.complete([{"role": "user", "content": prompt}], models=[llm.LIGHT_MODEL, llm.MODEL], attempts=1))
        facts = clean_json(learned.content or "{}").get("facts", [])
        profile["facts"] = list(dict.fromkeys((profile.get("facts", []) + facts)))[-30:]
        await db_save_profile(user, {"facts": profile["facts"]})
    except Exception: pass
    await db_save_conversation(user, conversation)
    return {"response": reply, "conversation_id": conversation_id, "title": conversation["title"],
            "action_ids": action_ids, "cards": cards, "mood": reply_mood(reply, cards)}
