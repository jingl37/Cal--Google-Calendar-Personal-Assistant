"""Class-schedule import: upload, review, then add as weekly events."""

import base64
import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import store
from calendar_assist import CURRENT_ACCOUNTS, DEFAULT_TARGET
from deps import any_calendar_user
from routes.common import zone_for
from routes.conversations import get_or_create_conversation
from routes.events import NewEventInput, create_event_everywhere
from schedule_import import (
    MAX_SAVED_PREVIEW_SIZE,
    MAX_SCHEDULE_SIZE,
    SUPPORTED_SCHEDULE_TYPES,
    WEEKDAYS,
    dated_summary,
    extract_schedule,
    first_class_occurrence,
    merge_duplicate_classes,
    schedule_summary,
    validate_dated,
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


class Exam(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    date: str
    start_time: str | None = None
    end_time: str | None = None
    location: str | None = None


class Deadline(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    date: str
    time: str | None = None


class ScheduleReviewInput(BaseModel):
    classes: list[ScheduleClass]
    # Left out by the old website, which only knows classes.
    exams: list[Exam] | None = None
    deadlines: list[Deadline] | None = None


def check(schedule: dict):
    """Everything on the list has to be complete before it can be added."""
    dated = [schedule.get("exams") or [], schedule.get("deadlines") or []]
    if schedule["classes"] or not any(dated):
        validate_schedule(schedule["classes"])
    validate_dated(*dated)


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
    if not (schedule["classes"] or schedule["exams"] or schedule["deadlines"]):
        raise HTTPException(status_code=422, detail=(
            "Every date in that one has already passed." if schedule["past"]
            else "I couldn't find any classes, exams or due dates. Try a clearer photo or PDF."))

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
    questions.append("When you are happy with these details, reply ‘add all’ and I’ll add them.")
    found = "\n".join(part for part in (schedule_summary(schedule), dated_summary(schedule)) if part)
    reply = f"I found these:\n{found}\n\nBefore I add anything to your calendar, { ' '.join(questions) }"
    conversation["messages"].append({"role": "bot", "text": reply, "created_at": now})
    await db_save_conversation(user, conversation)
    return {"response": reply, "conversation_id": conversation["id"], "title": conversation["title"], "classes": schedule["classes"],
            "exams": schedule["exams"], "deadlines": schedule["deadlines"], "past": schedule["past"]}


@router.put("/api/schedule/{conversation_id}")
async def update_schedule_review(conversation_id: str, input_data: ScheduleReviewInput, user: AuthUser = Depends(current_user)):
    """Save the user's edits to an extracted schedule without importing it yet."""
    conversation = await db_get_conversation(user, conversation_id)
    if not conversation or not conversation.get("pending_schedule"):
        raise HTTPException(status_code=404, detail="There is no pending schedule import in this chat.")
    classes = merge_duplicate_classes([item.model_dump() for item in input_data.classes])
    changed = {**conversation["pending_schedule"], "classes": classes, "missing": []}
    for key in ("exams", "deadlines"):
        if getattr(input_data, key) is not None:
            changed[key] = [item.model_dump() for item in getattr(input_data, key)]
    check(changed)
    conversation["pending_schedule"] = changed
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
async def import_schedule(conversation_id: str, timezone: str = "America/Toronto", user: AuthUser = Depends(any_calendar_user)):
    """Add the weekly classes, exams and due dates, only after the reviewed import is confirmed."""
    conversation = await db_get_conversation(user, conversation_id)
    schedule = conversation.get("pending_schedule") if conversation else None
    if not schedule:
        raise HTTPException(status_code=404, detail="There is no pending schedule import in this chat.")
    classes = schedule["classes"]
    exams, deadlines = schedule.get("exams") or [], schedule.get("deadlines") or []
    check(schedule)

    action_ids = []

    async def add_event(event: NewEventInput, origin: str):
        try:
            result = await create_event_everywhere(user, event, origin=origin)
        except HTTPException as exc:
            # What was added so far keeps its Undo in the activity list.
            raise HTTPException(status_code=502, detail=f"The import stopped after {len(action_ids)} items. {exc.detail}") from exc
        action_ids.append(result["action_id"])

    for item in classes:
        term_end = datetime.fromisoformat(item["end_date"]).strftime("%Y%m%dT235959Z")
        for weekday in item["days"]:
            start, end = first_class_occurrence(item, weekday, timezone)
            _, rrule_day = WEEKDAYS[weekday.lower()]
            await add_event(NewEventInput(
                title=item["name"], start=start.isoformat(), end=end.isoformat(), timezone=timezone,
                location=item.get("location") or "", description="Imported class schedule by Lately.",
                recurrence=[f"RRULE:FREQ=WEEKLY;BYDAY={rrule_day};UNTIL={term_end}"],
            ), "schedule")
    series, zone = len(action_ids), zone_for(timezone)

    def moment(day: str, clock: str) -> datetime:
        return datetime.strptime(f"{day} {clock}", "%Y-%m-%d %H:%M").replace(tzinfo=zone)

    for exam in exams:
        if exam.get("start_time"):
            start = moment(exam["date"], exam["start_time"])
            end = moment(exam["date"], exam["end_time"]) if exam.get("end_time") else start + timedelta(hours=1)
            times = {"start": start.isoformat(), "end": end.isoformat()}
        else:
            day = datetime.fromisoformat(exam["date"])
            times = {"start": exam["date"], "end": (day + timedelta(days=1)).date().isoformat(), "all_day": True}
        await add_event(NewEventInput(title=exam["title"], timezone=timezone, location=exam.get("location") or "",
                                      description="From your syllabus.", **times), "syllabus")
    for item in deadlines:
        _, action = await store.create_task(user, {
            "title": item["title"], "due_at": moment(item["date"], item.get("time") or "23:59").isoformat(), "origin": "syllabus"})
        action_ids.append(action["id"])
    created = len(action_ids)
    where = "Google Calendar" if CURRENT_ACCOUNTS.get() and DEFAULT_TARGET.get() else "Lately"
    conversation.pop("pending_schedule", None)
    now = datetime.now().isoformat()
    counts = [f"{n} {one if n == 1 else many}" for n, one, many in (
        (series, "weekly class series", "weekly class series"), (len(exams), "exam", "exams"), (len(deadlines), "due date", "due dates")) if n]
    reply = f"Added {', '.join(counts)} to {where}."
    conversation["messages"].append({"role": "bot", "text": reply, "created_at": now})
    await db_save_conversation(user, conversation)
    return {"message": reply, "created": created, "action_ids": action_ids}
