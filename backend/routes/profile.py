"""The signed-in user's profile and settings."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from routes.common import zone_for
from supabase_store import AuthUser, current_user, get_profile as db_get_profile, save_profile as db_save_profile

router = APIRouter()


class ProfileInput(BaseModel):
    role: str = ""
    display_name: str | None = None
    timezone: str | None = None
    morning_brief_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    onboarded: bool | None = None
    dado_voice: str | None = Field(default=None, pattern="^(cheerful|calm|sleepy)$")
    reminders: bool | None = None
    quiet_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    quiet_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")


@router.get("/api/profile")
async def get_profile(user: AuthUser = Depends(current_user)):
    return await db_get_profile(user)


@router.put("/api/profile")
async def update_profile(input_data: ProfileInput, user: AuthUser = Depends(current_user)):
    if input_data.timezone:
        zone_for(input_data.timezone)
    return await db_save_profile(user, input_data.model_dump(exclude_none=True))
