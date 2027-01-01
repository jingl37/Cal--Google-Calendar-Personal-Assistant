"""Connect, label and remove calendar accounts; pick the default calendar."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import accounts as acct
import config
from calendar_assist import get_account
from deps import any_calendar_user
from supabase_store import AuthUser, current_user, rest

router = APIRouter()


class GoogleCodeInput(BaseModel):
    code: str
    code_verifier: str
    redirect_uri: str
    client_id: str
    label: str | None = None


class GoogleTokenInput(BaseModel):
    access_token: str
    refresh_token: str | None = None
    expires_in: int | None = None


class AccountPatch(BaseModel):
    label: str | None = Field(default=None, max_length=40)
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")


class CalendarPatch(BaseModel):
    visible: bool | None = None
    is_default: bool | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")


async def accounts_payload(user: AuthUser) -> dict:
    accounts = await acct.list_accounts(user)
    calendars = await acct.list_calendars(user)
    for account in accounts:
        account["calendars"] = [c for c in calendars if c.get("account_id") == account["id"]]
    cal = next((c for c in calendars if c.get("account_id") is None), None)
    default = next((c for c in calendars if c.get("is_default")), None)
    return {"accounts": accounts, "cal_calendar": cal, "default_calendar_id": default["id"] if default else None}


@router.get("/api/accounts")
async def get_accounts(user: AuthUser = Depends(current_user)):
    await acct.ensure_cal_calendar(user)
    return await accounts_payload(user)


@router.get("/api/accounts/google/client")
async def google_web_client(user: AuthUser = Depends(current_user)):
    """The website's Google client id (public), so it can start Google sign-in."""
    if not config.GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=503, detail="Google sign-in isn't set up on the server yet.")
    return {"client_id": config.GOOGLE_CLIENT_ID}


@router.post("/api/accounts/google/code")
async def connect_google_with_code(input_data: GoogleCodeInput, user: AuthUser = Depends(current_user)):
    """Google sign-in from the app or website: trade the code, then add the account."""
    tokens = await acct.exchange_code(input_data.code, input_data.code_verifier, input_data.redirect_uri, input_data.client_id)
    if "https://www.googleapis.com/auth/calendar" not in tokens.get("scope", ""):
        raise HTTPException(status_code=400, detail="Lately needs calendar access. Connect again and leave the calendar box ticked.")
    account = await acct.save_google_account(user, tokens["access_token"], tokens.get("refresh_token"),
                                             tokens.get("expires_in"), input_data.client_id, input_data.label)
    return {"account_id": account["id"], **await accounts_payload(user)}


@router.post("/api/accounts/google/token")
async def connect_google_with_token(input_data: GoogleTokenInput, user: AuthUser = Depends(current_user)):
    """The web app's Google sign-in, which already holds tokens from Supabase."""
    account = await acct.save_google_account(user, input_data.access_token, input_data.refresh_token, input_data.expires_in)
    return {"account_id": account["id"], **await accounts_payload(user)}


@router.patch("/api/accounts/{account_id}")
async def update_account(account_id: str, input_data: AccountPatch, user: AuthUser = Depends(current_user)):
    await acct.get_account_row(user, account_id)
    changes = input_data.model_dump(exclude_none=True)
    if changes:
        await rest(user, "PATCH", "calendar_accounts", params={"id": f"eq.{account_id}"}, payload=changes)
    return await accounts_payload(user)


@router.post("/api/accounts/{account_id}/refresh")
async def refresh_account_calendars(account_id: str, user: AuthUser = Depends(any_calendar_user)):
    """Re-read an account's calendar list (new club calendar, changed access)."""
    row = await acct.get_account_row(user, account_id)
    try:
        bound = get_account(account_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail="Reconnect this Google account to continue.") from exc
    await acct.sync_calendar_list(user, row, bound.credentials.token)
    return await accounts_payload(user)


@router.delete("/api/accounts/{account_id}")
async def remove_account(account_id: str, user: AuthUser = Depends(current_user)):
    await acct.get_account_row(user, account_id)
    await acct.delete_account(user, account_id)
    return await accounts_payload(user)


@router.patch("/api/calendars/{calendar_id}")
async def update_calendar(calendar_id: str, input_data: CalendarPatch, user: AuthUser = Depends(current_user)):
    calendars = await acct.list_calendars(user)
    calendar = next((c for c in calendars if c["id"] == calendar_id), None)
    if not calendar:
        raise HTTPException(status_code=404, detail="That calendar isn't connected.")
    changes = input_data.model_dump(exclude_none=True)
    if changes.get("is_default"):
        if not calendar.get("writable"):
            raise HTTPException(status_code=400, detail="Pick a calendar you can edit as the default.")
        # Only one default: clear the old one first (a unique index enforces it).
        await rest(user, "PATCH", "calendars", params={"user_id": f"eq.{user.id}", "is_default": "is.true"},
                   payload={"is_default": False})
        changes["visible"] = True
    elif changes.get("is_default") is False:
        changes.pop("is_default")
    if changes:
        await rest(user, "PATCH", "calendars", params={"id": f"eq.{calendar_id}"}, payload=changes)
    return await accounts_payload(user)


# --- Legacy endpoints used by the current web app ---------------------------

@router.get("/api/auth/google/status")
async def google_connection_status(user: AuthUser = Depends(current_user)):
    google = [a for a in await acct.list_accounts(user) if a["provider"] == "google"]
    active = [a for a in google if a["status"] == "active"]
    return {"connected": bool(active), "email": active[0]["account_email"] if active else None}


@router.post("/api/auth/google/token")
async def store_google_connection(input_data: GoogleTokenInput, user: AuthUser = Depends(current_user)):
    await acct.save_google_account(user, input_data.access_token, input_data.refresh_token, input_data.expires_in)
    return {"connected": True}


@router.delete("/api/auth/google/token")
async def remove_google_connection(user: AuthUser = Depends(current_user)):
    for account in await acct.list_accounts(user):
        if account["provider"] == "google":
            await acct.delete_account(user, account["id"])
    return {"connected": False}
