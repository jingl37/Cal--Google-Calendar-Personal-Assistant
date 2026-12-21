"""Push notification tokens from the iPhone app."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

import store
from supabase_store import AuthUser, current_user

router = APIRouter()


class DeviceInput(BaseModel):
    token: str = Field(min_length=10, max_length=300)
    platform: str = Field(default="ios", pattern="^(ios|android|web)$")


@router.post("/api/devices")
async def register_device(input_data: DeviceInput, user: AuthUser = Depends(current_user)):
    await store.save_push_token(user, input_data.token, input_data.platform)
    return {"registered": True}
