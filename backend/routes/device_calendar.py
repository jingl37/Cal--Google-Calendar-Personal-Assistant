"""Apple Calendar events, sent up by the phone.

Only the phone can read Apple Calendar, so it sends the visible calendars'
events for a window of days. Lately keeps a read-only copy: Nico and the website
can see those events, and conflict checks count them.
"""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import sync
from accounts import delete_account, list_accounts, list_calendars
from supabase_store import AuthUser, current_user, rest

router = APIRouter()
LABEL = "Apple Calendar"


class DeviceEvent(BaseModel):
    # Meetings of a repeating event share an id on the phone, so the start is part of the key.
    id: str = Field(max_length=300)
    title: str = Field(default="", max_length=500)
    start: str
    end: str
    all_day: bool = False
    location: str = Field(default="", max_length=1000)
    notes: str = Field(default="", max_length=8000)
    timezone: str = ""


class DeviceCalendar(BaseModel):
    id: str
    name: str = Field(default="", max_length=200)
    color: str = Field(default="#AEC867", pattern=r"^#[0-9A-Fa-f]{6}$")
    events: list[DeviceEvent] = Field(default=[], max_length=3000)


class DeviceUpload(BaseModel):
    start: str
    end: str
    calendars: list[DeviceCalendar] = Field(max_length=100)


def _moment(text: str) -> datetime:
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="One of the events has a date Lately can't read.") from exc
    if not moment.tzinfo:
        raise HTTPException(status_code=422, detail="Event times need a time zone.")
    return moment


def _row(user: AuthUser, calendar_id: str, event: DeviceEvent) -> dict:
    if event.all_day:
        # The phone sends dates here, with the end being the day after.
        starts, ends = _moment(f"{event.start[:10]}T00:00:00+00:00"), _moment(f"{event.end[:10]}T00:00:00+00:00")
        ends = max(ends, starts + timedelta(days=1))
    else:
        starts, ends = _moment(event.start), _moment(event.end)
        ends = max(ends, starts)
    return {
        "user_id": user.id, "calendar_id": calendar_id, "external_id": f"{event.id}@{event.start}",
        "title": event.title or "Busy", "description": event.notes, "location": event.location,
        "starts_at": starts.isoformat(), "ends_at": ends.isoformat(), "all_day": event.all_day,
        "timezone": event.timezone or "UTC",
    }


async def _apple_account(user: AuthUser) -> dict | None:
    return next((a for a in await list_accounts(user) if a["provider"] == "apple"), None)


@router.post("/api/accounts/device/events")
async def upload_device_events(input_data: DeviceUpload, user: AuthUser = Depends(current_user)):
    start, end = _moment(input_data.start), _moment(input_data.end)
    async with sync.lock_for(user):
        calendars = await list_calendars(user)
        # The same Google calendar often sits on the iPhone too; Google's own copy wins.
        google = {a["id"] for a in await list_accounts(user) if a["provider"] == "google"}
        already = {c["external_id"].lower() for c in calendars if c.get("account_id") in google}
        sent = [c for c in input_data.calendars if c.name.lower() not in already]

        account = await _apple_account(user)
        if not account:
            account = (await rest(user, "POST", "calendar_accounts", prefer="return=representation", payload={
                "user_id": user.id, "provider": "apple", "label": LABEL, "color": "#AEC867"}))[0]
        known = {c["external_id"]: c for c in calendars if c.get("account_id") == account["id"]}
        for external_id, calendar in known.items():
            if external_id not in {c.id for c in sent}:
                await rest(user, "DELETE", "calendars", params={"id": f'eq.{calendar["id"]}', "user_id": f"eq.{user.id}"})
        count = 0
        for item in sent:
            looks = {"name": item.name or LABEL, "color": item.color}
            calendar = known.get(item.id)
            if not calendar:
                calendar = (await rest(user, "POST", "calendars", prefer="return=representation", payload={
                    **looks, "user_id": user.id, "account_id": account["id"], "external_id": item.id, "access_role": "reader"}))[0]
            elif any(calendar[k] != v for k, v in looks.items()):
                await rest(user, "PATCH", "calendars", params={"id": f'eq.{calendar["id"]}', "user_id": f"eq.{user.id}"}, payload=looks)
            rows = {row["external_id"]: row for row in (_row(user, calendar["id"], e) for e in item.events)}
            count += len(rows)
            await sync.replace_window(user, calendar, rows, start, end)
    return {"calendars": len(sent), "events": count}


@router.delete("/api/accounts/device")
async def remove_device_events(user: AuthUser = Depends(current_user)):
    """Disconnecting Apple Calendar removes Lately's copy of it."""
    account = await _apple_account(user)
    if account:
        await delete_account(user, account["id"])
    return {"removed": True}
