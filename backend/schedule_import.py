"""Turn a class-schedule image or PDF into weekly recurring classes."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from google.genai import types

from llm import call_gemini, clean_json, client

WEEKDAYS = {
    "monday": (0, "MO"), "tuesday": (1, "TU"), "wednesday": (2, "WE"),
    "thursday": (3, "TH"), "friday": (4, "FR"), "saturday": (5, "SA"), "sunday": (6, "SU"),
}
SUPPORTED_SCHEDULE_TYPES = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
MAX_SCHEDULE_SIZE = 15 * 1024 * 1024
MAX_SAVED_PREVIEW_SIZE = 3 * 1024 * 1024


def extract_schedule(file_bytes, mime_type, timezone):
    """Ask Gemini to turn an uploaded schedule into structured class details."""
    prompt = f"""Read this class schedule image or PDF. Extract classes accurately into JSON only—no markdown.
Return exactly this shape: {{"classes":[{{"name":"", "days":["Monday"], "start_time":"HH:MM", "end_time":"HH:MM", "location":"" or null, "start_date":"YYYY-MM-DD" or null, "end_date":"YYYY-MM-DD" or null}}], "missing":["..."], "notes":["..."]}}.
Use 24-hour time. Do not guess unreadable names, days, dates, locations, or term boundaries; place missing information in `missing` instead. The user's timezone is {timezone}."""
    response = call_gemini(lambda model: client.models.generate_content(
        model=model,
        contents=[types.Part.from_bytes(data=file_bytes, mime_type=mime_type), prompt],
        config=types.GenerateContentConfig(temperature=0),
    ))
    # Only keep classes that have enough information to be reviewed safely.
    data = clean_json(response.text or "{}")
    classes = [item for item in data.get("classes", []) if item.get("name") and item.get("days") and item.get("start_time") and item.get("end_time")]
    classes = merge_duplicate_classes(classes)
    return {"classes": classes, "missing": data.get("missing", []), "notes": data.get("notes", [])}


def schedule_summary(schedule):
    """Format extracted classes as a readable message for the user to confirm."""
    classes = schedule["classes"]
    lines = [f"• {item['name']} — {', '.join(item['days'])}, {item['start_time']}–{item['end_time']}" + (f" ({item['location']})" if item.get("location") else "") for item in classes]
    return "\n".join(lines)


def merge_duplicate_classes(classes):
    """Merge repeated extractions of the same course meeting and combine its days."""
    merged = {}
    for item in classes:
        key = (
            item["name"].strip().lower(), item["start_time"], item["end_time"],
            (item.get("location") or "").strip().lower(), item.get("start_date"), item.get("end_date"),
        )
        if key not in merged:
            merged[key] = {**item, "days": list(dict.fromkeys(item["days"]))}
        else:
            merged[key]["days"] = list(dict.fromkeys(merged[key]["days"] + item["days"]))
    return list(merged.values())


def validate_schedule(classes):
    """Check dates, times, and weekdays before importing recurring events."""
    if not classes:
        raise HTTPException(status_code=422, detail="Add at least one class before importing.")
    for item in classes:
        if not item.get("start_date") or not item.get("end_date"):
            raise HTTPException(status_code=422, detail="Add the term start and end dates before importing.")
        try:
            start_date = datetime.fromisoformat(item["start_date"]).date()
            end_date = datetime.fromisoformat(item["end_date"]).date()
            datetime.strptime(item["start_time"], "%H:%M")
            datetime.strptime(item["end_time"], "%H:%M")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Use valid dates and 24-hour times for every class.") from exc
        if end_date < start_date or item["end_time"] <= item["start_time"]:
            raise HTTPException(status_code=422, detail="Check that every class ends after it starts and the term dates are in order.")
        if any(day.lower() not in WEEKDAYS for day in item["days"]):
            raise HTTPException(status_code=422, detail="Each class needs a valid weekday.")
        for day in item["days"]:
            target_day, _ = WEEKDAYS[day.lower()]
            if start_date + timedelta(days=(target_day - start_date.weekday()) % 7) > end_date:
                raise HTTPException(status_code=422, detail=f"{item['name']} has no {day} meeting within the selected term.")


def first_class_occurrence(item, weekday, timezone):
    """Find the first matching weekday in the supplied term."""
    start_date = datetime.fromisoformat(item["start_date"]).date()
    target_day, _ = WEEKDAYS[weekday.lower()]
    days_until = (target_day - start_date.weekday()) % 7
    date = start_date + timedelta(days=days_until)
    start_time = datetime.strptime(item["start_time"], "%H:%M").time()
    end_time = datetime.strptime(item["end_time"], "%H:%M").time()
    zone = ZoneInfo(timezone)
    return datetime.combine(date, start_time, tzinfo=zone), datetime.combine(date, end_time, tzinfo=zone)
