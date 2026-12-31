"""Push notification tokens from the phone app."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

import config
import store
from routes.common import zone_for
from supabase_store import AuthUser, current_user, save_profile

router = APIRouter()

TOKEN = Field(max_length=300, pattern=r"^Expo(nent)?PushToken\[[\w-]+\]$")


class DeviceInput(BaseModel):
    token: str = TOKEN
    platform: str = Field(default="ios", pattern="^(ios|android)$")
    timezone: str | None = None


class GoneInput(BaseModel):
    token: str = TOKEN


@router.post("/api/devices")
async def register_device(input_data: DeviceInput, user: AuthUser = Depends(current_user)):
    if input_data.timezone:
        # Briefs and quiet hours follow the phone when its owner travels.
        zone_for(input_data.timezone)
        await save_profile(user, {"timezone": input_data.timezone})
    await store.save_push_token(user, input_data.token, input_data.platform)
    # When the server sends the brief, the phone skips its own.
    return {"registered": True, "alerts": config.ALERTS_ENABLED}


@router.delete("/api/devices")
async def remove_device(input_data: GoneInput, user: AuthUser = Depends(current_user)):
    """Logging out: this phone stops getting this person's alerts."""
    await store.delete_push_token(user, input_data.token)
    return {"removed": True}
