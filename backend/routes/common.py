"""Helpers shared by the route modules."""

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

from config import DEFAULT_TIMEZONE


def zone_for(timezone: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(timezone or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Unknown time zone.") from exc


def day_window(date: str, days: int, timezone: str) -> tuple[datetime, datetime]:
    zone = zone_for(timezone)
    try:
        start = datetime.fromisoformat(date).replace(tzinfo=zone)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Use a YYYY-MM-DD date.") from exc
    return start, start + timedelta(days=days)


def google_item(event: dict, timezone: str) -> dict:
    """A Google event in the app's agenda shape."""
    start, end = event.get("start", {}), event.get("end", {})
    return {
        "id": event["id"],
        "kind": "event",
        "title": event.get("summary") or "Untitled event",
        "description": event.get("description") or "",
        "location": event.get("location") or "",
        "start": start.get("dateTime") or start.get("date"),
        "end": end.get("dateTime") or end.get("date"),
        "allDay": "date" in start and "dateTime" not in start,
        "timezone": start.get("timeZone") or timezone,
        "color": event.get("color") or "#7C6CF2",
        "origin": "sync",
        "repeats": bool(event.get("recurringEventId")),
        "source": {
            "type": "google",
            "accountId": event.get("accountId"),
            "accountLabel": event.get("accountLabel", ""),
            "calendarId": event.get("calendarId", "primary"),
            "calendarName": event.get("calendarName", ""),
            "writable": event.get("accessRole") in ("owner", "writer"),
        },
    }


def store_item(row: dict, color: str = "#7C6CF2", calendar: dict | None = None, account: dict | None = None) -> dict:
    """A stored event in the agenda shape: Lately's own, or a copy from Google or an iPhone."""
    source = {"type": "cal", "calendarId": row["calendar_id"], "writable": True}
    if calendar and account:
        google = account["provider"] == "google"
        source = {
            "type": "google" if google else "device",
            "accountId": account["id"], "accountLabel": account.get("label") or "",
            "calendarId": calendar["external_id"], "calendarName": calendar.get("name") or "",
            "writable": google and calendar.get("access_role") in ("owner", "writer"),
        }
        row = {**row, "id": row["external_id"]}
    all_day = row.get("all_day", False)
    return {
        "id": row["id"],
        "kind": "event",
        "title": row["title"],
        "description": row.get("description") or "",
        "location": row.get("location") or "",
        # All-day events are dates, not moments, or they would shift with the time zone.
        "start": row["starts_at"][:10] if all_day else row["starts_at"],
        "end": row["ends_at"][:10] if all_day else row["ends_at"],
        "allDay": all_day,
        "repeats": bool(row.get("series_id") or (calendar and re.search(r"_\d{8}(T\d{6}Z)?$", row["id"]))),
        "timezone": row.get("timezone") or DEFAULT_TIMEZONE,
        "color": color,
        "origin": row.get("origin", "manual"),
        "originNote": row.get("origin_note", ""),
        "source": source,
    }


def task_item(row: dict) -> dict:
    return {
        "id": row["id"],
        "kind": "task",
        "title": row["title"],
        "notes": row.get("notes") or "",
        "due": row.get("due_at"),
        "status": row.get("status", "open"),
        "estimateMinutes": row.get("estimate_minutes"),
        "committed": row.get("committed", False),
        "blocked": bool(row.get("block_event_id")),
        "origin": row.get("origin", "manual"),
    }
