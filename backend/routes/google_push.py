"""Google calls this when a watched calendar changes."""

import hmac

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException

import sync
from accounts import bound_google_accounts
from calendar_assist import set_calendar_accounts
from supabase_store import AuthUser, admin_rest

router = APIRouter()


async def sync_in_background(user: AuthUser):
    accounts, target = await bound_google_accounts(user)
    set_calendar_accounts(accounts, target)
    await sync.sync_all(user, force=True)


@router.post("/api/google/changes", status_code=204)
async def google_changed(
    background: BackgroundTasks,
    x_goog_channel_id: str = Header(default=""),
    x_goog_channel_token: str = Header(default=""),
    x_goog_resource_state: str = Header(default=""),
):
    # Anyone can call this address, so only a token we signed counts.
    if not x_goog_channel_id or not hmac.compare_digest(
            x_goog_channel_token.encode(), sync.channel_token(x_goog_channel_id).encode()):
        raise HTTPException(status_code=403, detail="Unknown channel.")
    if x_goog_resource_state == "sync":
        return  # Google's hello when the channel opens
    rows = await admin_rest("GET", "calendars", params={"watch_channel_id": f"eq.{x_goog_channel_id}", "select": "user_id"})
    if rows:
        background.add_task(sync_in_background, AuthUser(id=rows[0]["user_id"], email="", token="", service=True))
