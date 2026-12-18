"""Class-schedule import: upload, review, then add as weekly events."""

import base64
import json
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import store
from calendar_assist import ACTION_SINK, create_new_calendar_event
from deps import calendar_user
from routes.conversations import get_or_create_conversation
from schedule_import import (
    MAX_SAVED_PREVIEW_SIZE,
    MAX_SCHEDULE_SIZE,
    SUPPORTED_SCHEDULE_TYPES,
    WEEKDAYS,
    extract_schedule,
    first_class_occurrence,
    merge_duplicate_classes,
    schedule_summary,
    validate_schedule,
)
from supabase_store import (
    AuthUser,
    current_user,
    get_conversation as db_get_conversation,
    save_conversation as db_save_conversation,
)

router = APIRouter()


class ScheduleClass(BaseModel):
    name: str
    days: list[str]
    start_time: str
    end_time: str
    location: str | None = None
    start_date: str | None = None
    end_date: str | None = None


class ScheduleReviewInput(BaseModel):
    classes: list[ScheduleClass]


@router.post("/api/schedule/upload")
async def upload_schedule(
    file: UploadFile = File(...),
    conversation_id: str | None = Form(None),
    timezone: str = Form("America/Toronto"),
    name: str = Form("there"),
    user: AuthUser = Depends(current_user),
):
    # Validate the upload before sending it to the model for analysis.
    mime_type = file.content_type or ""
    if mime_type not in SUPPORTED_SCHEDULE_TYPES:
        raise HTTPException(status_code=415, detail="Upload a PDF, PNG, JPG, or WEBP schedule.")
    file_bytes = await file.read()
    if not file_bytes or len(file_bytes) > MAX_SCHEDULE_SIZE:
        raise HTTPException(status_code=413, detail="Use a schedule file smaller than 15 MB.")
    try:
        # The model call is synchronous; keep the long analysis off the event loop.
        schedule = await run_in_threadpool(extract_schedule, file_bytes, mime_type, timezone)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=422, detail="I couldn't read a class schedule from that file. Try a clearer image or PDF.") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Schedule analysis failed: {exc}") from exc
    if not schedule["classes"]:
        raise HTTPException(status_code=422, detail="I couldn't identify any complete classes. Try a clearer schedule image or PDF.")

    conversation = await get_or_create_conversation(user, conversation_id, "Import class schedule")
    # Store the extracted schedule, but never add events until the user confirms.
    conversation["pending_schedule"] = schedule
    now = datetime.now().isoformat()
    uploaded_message = {
        "role": "user",
        "text": file.filename or "Uploaded schedule",
        "created_at": now,
    }
    # Keep a private inline preview for ordinary schedule screenshots. Large
    # files and PDFs remain filename-only to avoid bloating conversation data.
    if mime_type.startswith("image/") and len(file_bytes) <= MAX_SAVED_PREVIEW_SIZE:
        encoded = base64.b64encode(file_bytes).decode("ascii")
        uploaded_message["image_url"] = f"data:{mime_type};base64,{encoded}"
    conversation["messages"].append(uploaded_message)
    questions = list(schedule["missing"])
    if any(not item.get("location") for item in schedule["classes"]):
        questions.append("Would you like to add locations for any classes?")
    if any(not item.get("start_date") or not item.get("end_date") for item in schedule["classes"]):
        questions.append("What are the first and last dates of the term?")
    questions.append("When you are happy with these details, reply ‘add all classes’ and I’ll create the recurring events.")
    reply = f"I found these classes:\n{schedule_summary(schedule)}\n\nBefore I add anything to Google Calendar, { ' '.join(questions) }"
    conversation["messages"].append({"role": "bot", "text": reply, "created_at": now})
    await db_save_conversation(user, conversation)
    return {"response": reply, "conversation_id": conversation["id"], "title": conversation["title"], "classes": schedule["classes"]}


@router.put("/api/schedule/{conversation_id}")
async def update_schedule_review(conversation_id: str, input_data: ScheduleReviewInput, user: AuthUser = Depends(current_user)):
    """Save the user's edits to an extracted schedule without importing it yet."""
    conversation = await db_get_conversation(user, conversation_id)
    if not conversation or not conversation.get("pending_schedule"):
        raise HTTPException(status_code=404, detail="There is no pending schedule import in this chat.")
    classes = merge_duplicate_classes([item.model_dump() for item in input_data.classes])
    validate_schedule(classes)
    conversation["pending_schedule"]["classes"] = classes
    conversation["pending_schedule"]["missing"] = []
    await db_save_conversation(user, conversation)
    return {"classes": classes, "message": "Schedule details saved. Review them once more, then add your classes."}


@router.delete("/api/schedule/{conversation_id}")
async def cancel_schedule_import(conversation_id: str, user: AuthUser = Depends(current_user)):
    """Discard an extracted schedule before anything reaches Google Calendar."""
    conversation = await db_get_conversation(user, conversation_id)
    if not conversation or not conversation.get("pending_schedule"):
        raise HTTPException(status_code=404, detail="There is no pending schedule import in this chat.")
    conversation.pop("pending_schedule", None)
    await db_save_conversation(user, conversation)
    return {"message": "Schedule import cancelled. No calendar events were added."}


@router.post("/api/schedule/{conversation_id}/import")
async def import_schedule(conversation_id: str, timezone: str = "America/Toronto", user: AuthUser = Depends(calendar_user)):
    """Create weekly Google Calendar series only after the reviewed import is confirmed."""
    conversation = await db_get_conversation(user, conversation_id)
    schedule = conversation.get("pending_schedule") if conversation else None
    if not schedule:
        raise HTTPException(status_code=404, detail="There is no pending schedule import in this chat.")
    classes = schedule["classes"]
    validate_schedule(classes)

    def create_series():
        """Blocking Google Calendar writes, reporting how far they got."""
        created = 0
        for item in classes:
            term_end = datetime.fromisoformat(item["end_date"]).strftime("%Y%m%dT235959Z")
            for weekday in item["days"]:
                start, end = first_class_occurrence(item, weekday, timezone)
                _, rrule_day = WEEKDAYS[weekday.lower()]
                result = create_new_calendar_event(
                    summary=item["name"], start_time=start.isoformat(), end_time=end.isoformat(),
                    time_zone=timezone, location=item.get("location") or None,
                    description="Imported class schedule by Cal.",
                    recurrence=[f"RRULE:FREQ=WEEKLY;BYDAY={rrule_day};UNTIL={term_end}"],
                )
                if isinstance(result, str) and result.startswith('{"error"'):
                    raise RuntimeError(f"stopped after {created} recurring series: {result}")
                created += 1
        return created

    try:
        created = await run_in_threadpool(create_series)
    except Exception as exc:
        # Keep Undo for the series that did get added before the failure.
        await store.flush_recorded_actions(user, ACTION_SINK.get(), "user")
        raise HTTPException(status_code=502, detail=f"Calendar import {exc}") from exc
    action_ids = [entry["id"] for entry in await store.flush_recorded_actions(user, ACTION_SINK.get(), "user")]
    conversation.pop("pending_schedule", None)
    now = datetime.now().isoformat()
    reply = f"Added {created} weekly class {'series' if created == 1 else 'series in total'} to Google Calendar."
    conversation["messages"].append({"role": "bot", "text": reply, "created_at": now})
    await db_save_conversation(user, conversation)
    return {"message": reply, "created": created, "action_ids": action_ids}
