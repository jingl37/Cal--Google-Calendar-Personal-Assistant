"""Request dependencies that bind the signed-in user's calendar accounts."""

from fastapi import Depends, HTTPException

from accounts import bound_google_accounts
from calendar_assist import CURRENT_ACCOUNTS, set_calendar_accounts, start_recording
from supabase_store import AuthUser, current_user


async def any_calendar_user(user: AuthUser = Depends(current_user)) -> AuthUser:
    """Bind whatever Google accounts work. Fine to have none (Lately-only use)."""
    accounts, target = await bound_google_accounts(user)
    set_calendar_accounts(accounts, target)
    start_recording()
    return user


async def calendar_user(user: AuthUser = Depends(any_calendar_user)) -> AuthUser:
    """Like any_calendar_user, but the route needs at least one Google account."""
    if not CURRENT_ACCOUNTS.get():
        raise HTTPException(status_code=409, detail="Connect Google Calendar to continue.")
    return user
