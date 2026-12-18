"""Chat with Cal: a Gemini turn that can act on the user's calendars."""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from google.genai import types
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import store
from calendar_assist import ACTION_SINK
from deps import calendar_user
from guardrails import calendar_tools
from llm import GeminiUnavailable, call_gemini, clean_json, client
from routes.conversations import get_or_create_conversation
from routes.events import load_user_facts
from supabase_store import AuthUser, save_conversation as db_save_conversation, save_profile as db_save_profile
from agent_tasks import TASK_SINK, add_task, start_task_sink

router = APIRouter()


class ChatInput(BaseModel):
    message: str
    conversation_id: str | None = None
    timezone: str = "America/Toronto"
    name: str = "there"


@router.post("/api/chat")
async def chat_with_ai(input_data: ChatInput, user: AuthUser = Depends(calendar_user)):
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
    instruction = f"""You are Cal, {input_data.name}'s thoughtful personal calendar assistant.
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
        """Blocking Gemini turn, including any calendar tool calls it makes."""
        def once(model):
            chat = client.chats.create(
                model=model,
                config=types.GenerateContentConfig(tools=[*calendar_tools, add_task], temperature=0.5, system_instruction=instruction),
            )
            return chat.send_message(input_data.message)
        return call_gemini(once)

    task_requests = start_task_sink()
    try:
        # The SDK is synchronous and a turn with tool calls can take tens of
        # seconds, which would otherwise stall every other request.
        response = await run_in_threadpool(ask_cal)
        reply = response.text or "I couldn't create a response. Please try again."
    except GeminiUnavailable as exc:
        # Raw provider JSON is noise to the user; say what happened plainly.
        raise HTTPException(status_code=503, detail="Cal is busy right now — Google's model is overloaded. Try again in a moment.") from exc
    except Exception as exc:
        # Anything the agent already changed keeps its Undo entry.
        await store.flush_recorded_actions(user, ACTION_SINK.get(), "agent")
        raise HTTPException(status_code=500, detail=f"Backend Error: {exc}") from exc

    # Record what the agent changed so the app can offer Undo.
    action_ids = [entry["id"] for entry in await store.flush_recorded_actions(user, ACTION_SINK.get(), "agent")]
    for values in task_requests:
        _, action = await store.create_task(user, {k: v for k, v in values.items() if v is not None}, actor="agent")
        action_ids.append(action["id"])
    TASK_SINK.set(None)

    # Save Cal's reply too, so it is available when the user returns to this chat.
    conversation["messages"].append({"role": "bot", "text": reply, "created_at": datetime.now().isoformat()})
    # Quietly extract durable personal facts after each conversation turn.
    try:
        learned = await run_in_threadpool(lambda: call_gemini(lambda model: client.models.generate_content(model=model, contents=f"Extract durable personal facts/preferences from this message only. Return JSON {{\"facts\":[\"...\"]}}. Do not include temporary plans, sensitive data, or guesses. Message: {input_data.message}", config=types.GenerateContentConfig(temperature=0)), attempts=1))
        facts = clean_json(learned.text or "{}").get("facts", [])
        profile["facts"] = list(dict.fromkeys((profile.get("facts", []) + facts)))[-30:]
        await db_save_profile(user, {"facts": profile["facts"]})
    except Exception: pass
    await db_save_conversation(user, conversation)
    return {"response": reply, "conversation_id": conversation_id, "title": conversation["title"], "action_ids": action_ids}
