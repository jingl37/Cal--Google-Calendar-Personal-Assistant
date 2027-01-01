"""Connected calendar accounts: storage, OAuth tokens and calendar lists.

A user can connect several Google accounts. Tokens are Fernet-encrypted and
kept in calendar_account_secrets, which only the backend's secret key can read.
"""

import os
from datetime import datetime, timedelta, timezone

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from google.oauth2.credentials import Credentials
from starlette.concurrency import run_in_threadpool

import config
from calendar_assist import SCOPES, BoundAccount, WriteTarget, discover_calendars
from supabase_store import AuthUser, admin_rest, rest

TOKEN_URL = "https://oauth2.googleapis.com/token"
# Google access tokens last an hour; assume that when the provider omits it.
DEFAULT_TOKEN_LIFETIME = 3600
# Refresh a little early so a token never expires mid-request.
REFRESH_MARGIN = timedelta(minutes=2)
ACCOUNT_COLORS = ["#7C6CF2", "#F2994A", "#27AE60", "#EB5757", "#2D9CDB", "#BB6BD9"]
CAL_CALENDAR_ID = "cal"


# ---------------------------------------------------------------------------
# Encryption
# ---------------------------------------------------------------------------

def _cipher() -> Fernet:
    key = os.getenv("TOKEN_ENCRYPTION_KEY", "")
    if not key:
        raise HTTPException(status_code=503, detail="Token encryption is not configured.")
    try:
        return Fernet(key.encode())
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Token encryption key is invalid.") from exc


def _encrypt(value: str | None) -> str | None:
    return _cipher().encrypt(value.encode()).decode() if value else None


def _decrypt(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _cipher().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise HTTPException(status_code=503, detail="Stored Google credentials cannot be decrypted.") from exc


# ---------------------------------------------------------------------------
# Google OAuth
# ---------------------------------------------------------------------------

def allowed_client_ids() -> set[str]:
    return {client_id for client_id in (config.GOOGLE_CLIENT_ID, config.GOOGLE_IOS_CLIENT_ID) if client_id}


def _client_secret_for(client_id: str | None) -> str | None:
    # Only the web client has a secret. iOS clients use PKCE instead.
    return config.GOOGLE_CLIENT_SECRET if client_id == config.GOOGLE_CLIENT_ID else None


async def exchange_code(code: str, code_verifier: str, redirect_uri: str, client_id: str) -> dict:
    """Trade an authorization code from the iPhone app for tokens."""
    if client_id not in allowed_client_ids():
        raise HTTPException(status_code=400, detail="This Google sign-in isn't from a Lately app.")
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "code_verifier": code_verifier,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
    }
    secret = _client_secret_for(client_id)
    if secret:
        data["client_secret"] = secret
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(TOKEN_URL, data=data)
    if response.status_code != 200:
        raise HTTPException(status_code=400, detail="Google didn't accept that sign-in. Try connecting again.")
    return response.json()


async def _refresh_access_token(refresh_token: str, client_id: str | None) -> dict:
    client_id = client_id or config.GOOGLE_CLIENT_ID
    data = {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id}
    secret = _client_secret_for(client_id)
    if secret:
        data["client_secret"] = secret
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(TOKEN_URL, data=data)
    if response.status_code != 200:
        raise PermissionError(response.text[:200])
    return response.json()


def _credentials(access_token: str) -> Credentials:
    # Lately refreshes tokens itself (iOS clients have no secret, which
    # google-auth can't refresh), so the credentials carry only the token.
    return Credentials(token=access_token, scopes=SCOPES)


async def google_account_email(access_token: str) -> str:
    """The primary calendar's id is the account's email address."""
    def lookup():
        service = BoundAccount(id="lookup", credentials=_credentials(access_token)).service()
        return service.calendars().get(calendarId="primary").execute().get("id", "")
    try:
        return await run_in_threadpool(lookup)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Lately couldn't read that Google Calendar.") from exc


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

async def list_accounts(user: AuthUser) -> list[dict]:
    return await rest(user, "GET", "calendar_accounts", params={
        "user_id": f"eq.{user.id}", "select": "*", "order": "created_at.asc",
    }) or []


async def list_calendars(user: AuthUser) -> list[dict]:
    return await rest(user, "GET", "calendars", params={
        "user_id": f"eq.{user.id}", "select": "*", "order": "created_at.asc",
    }) or []


async def get_account_row(user: AuthUser, account_id: str) -> dict:
    rows = await rest(user, "GET", "calendar_accounts", params={
        "id": f"eq.{account_id}", "user_id": f"eq.{user.id}", "select": "*",
    })
    if not rows:
        raise HTTPException(status_code=404, detail="That account isn't connected.")
    return rows[0]


async def _secrets(user: AuthUser) -> dict[str, dict]:
    rows = await admin_rest("GET", "calendar_account_secrets", params={"user_id": f"eq.{user.id}", "select": "*"})
    return {row["account_id"]: row for row in rows or []}


async def save_google_account(
    user: AuthUser,
    access_token: str,
    refresh_token: str | None,
    expires_in: int | None,
    client_id: str | None = None,
    label: str | None = None,
) -> dict:
    """Add or reconnect a Google account, then sync its calendar list."""
    email = await google_account_email(access_token)
    existing = await rest(user, "GET", "calendar_accounts", params={
        "user_id": f"eq.{user.id}", "provider": "eq.google", "account_email": f"eq.{email}", "select": "*",
    })
    if existing:
        account = existing[0]
        if account["status"] != "active":
            await rest(user, "PATCH", "calendar_accounts", params={"id": f"eq.{account['id']}"},
                       payload={"status": "active"})
    else:
        count = len([a for a in await list_accounts(user) if a["provider"] == "google"])
        rows = await rest(user, "POST", "calendar_accounts", prefer="return=representation", payload={
            "user_id": user.id,
            "provider": "google",
            "account_email": email,
            "label": label or ("Personal" if count == 0 else email.split("@", 1)[-1].split(".")[0].title()),
            "color": ACCOUNT_COLORS[count % len(ACCOUNT_COLORS)],
        })
        account = rows[0]

    current = (await _secrets(user)).get(account["id"], {})
    expiry = datetime.now(timezone.utc) + timedelta(seconds=expires_in or DEFAULT_TOKEN_LIFETIME)
    await admin_rest("POST", "calendar_account_secrets", params={"on_conflict": "account_id"},
                     prefer="resolution=merge-duplicates", payload={
        "account_id": account["id"],
        "user_id": user.id,
        "encrypted_access_token": _encrypt(access_token),
        # Google only sends a refresh token on first consent; keep the old one.
        "encrypted_refresh_token": _encrypt(refresh_token) if refresh_token else current.get("encrypted_refresh_token"),
        # Always record an expiry, or the token would never be refreshed.
        "token_expiry": expiry.isoformat(),
        "scopes": SCOPES,
        "oauth_client_id": client_id or current.get("oauth_client_id") or config.GOOGLE_CLIENT_ID,
    })
    await sync_calendar_list(user, account, access_token)
    return account


async def sync_calendar_list(user: AuthUser, account: dict, access_token: str) -> list[dict]:
    """Copy an account's calendars into Lately, keeping the user's settings."""
    service_account = BoundAccount(id=account["id"], credentials=_credentials(access_token))
    found = await run_in_threadpool(lambda: discover_calendars(service_account.service()))
    known = {row["external_id"]: row for row in await list_calendars(user) if row.get("account_id") == account["id"]}
    has_default = any(row.get("is_default") for row in await list_calendars(user))
    for calendar in found:
        payload = {
            "name": calendar["name"],
            "color": calendar["color"],
            "access_role": calendar["access_role"],
        }
        if calendar["external_id"] in known:
            await rest(user, "PATCH", "calendars", params={"id": f"eq.{known[calendar['external_id']]['id']}"}, payload=payload)
        else:
            make_default = calendar["primary"] and not has_default
            has_default = has_default or make_default
            await rest(user, "POST", "calendars", payload={
                **payload,
                "user_id": user.id,
                "account_id": account["id"],
                "external_id": calendar["external_id"],
                "is_default": make_default,
            })
    return await list_calendars(user)


async def ensure_cal_calendar(user: AuthUser) -> dict:
    """Lately's own calendar, which holds Lately-only events. Created on first use."""
    rows = await rest(user, "GET", "calendars", params={
        "user_id": f"eq.{user.id}", "account_id": "is.null", "select": "*",
    })
    if rows:
        return rows[0]
    # Not the default unless the user picks "Only in Lately": new events
    # normally go to a Google calendar too.
    rows = await rest(user, "POST", "calendars", prefer="return=representation", payload={
        "user_id": user.id, "account_id": None, "external_id": CAL_CALENDAR_ID,
        "name": "Lately", "color": "#7C6CF2", "access_role": "owner", "is_default": False,
    })
    return rows[0]


async def mark_needs_reconnect(user: AuthUser, account_id: str):
    await rest(user, "PATCH", "calendar_accounts", params={"id": f"eq.{account_id}"}, payload={"status": "needs_reconnect"})


async def delete_account(user: AuthUser, account_id: str):
    # Secrets and calendars cascade from the account row.
    await rest(user, "DELETE", "calendar_accounts", params={"id": f"eq.{account_id}", "user_id": f"eq.{user.id}"})


# ---------------------------------------------------------------------------
# Binding accounts to a request
# ---------------------------------------------------------------------------

async def bound_google_accounts(user: AuthUser) -> tuple[list[BoundAccount], WriteTarget | None]:
    """Live credentials for every working Google account, plus the write target.

    An account whose refresh token Google rejects is flagged needs_reconnect
    and skipped, so one dead account never breaks the whole calendar.
    """
    accounts = [row for row in await list_accounts(user) if row["provider"] == "google"]
    secrets = await _secrets(user)
    calendars = await list_calendars(user)
    bound: list[BoundAccount] = []
    now = datetime.now(timezone.utc)
    for row in accounts:
        secret = secrets.get(row["id"])
        if not secret or row["status"] != "active":
            continue
        access_token = _decrypt(secret.get("encrypted_access_token"))
        expiry = datetime.fromisoformat(secret["token_expiry"]) if secret.get("token_expiry") else now
        if not access_token or expiry - REFRESH_MARGIN <= now:
            refresh_token = _decrypt(secret.get("encrypted_refresh_token"))
            if not refresh_token:
                await mark_needs_reconnect(user, row["id"])
                continue
            try:
                fresh = await _refresh_access_token(refresh_token, secret.get("oauth_client_id"))
            except PermissionError:
                # Revoked, or expired because the OAuth consent screen is in Testing.
                await mark_needs_reconnect(user, row["id"])
                continue
            access_token = fresh["access_token"]
            await admin_rest("PATCH", "calendar_account_secrets", params={"account_id": f"eq.{row['id']}"}, payload={
                "encrypted_access_token": _encrypt(access_token),
                "token_expiry": (now + timedelta(seconds=fresh.get("expires_in") or DEFAULT_TOKEN_LIFETIME)).isoformat(),
            })
        own = [c for c in calendars if c.get("account_id") == row["id"]]
        if not own:
            # Accounts copied over from the old google_connections table have
            # no calendar rows yet; fill them in on first use.
            calendars = await sync_calendar_list(user, row, access_token)
            own = [c for c in calendars if c.get("account_id") == row["id"]]
        bound.append(BoundAccount(
            id=row["id"],
            credentials=_credentials(access_token),
            label=row.get("label") or "",
            color=row.get("color") or ACCOUNT_COLORS[0],
            calendars=own or None,
        ))

    target = None
    default = next((c for c in calendars if c.get("is_default")), None)
    if default and default.get("account_id") is None:
        target = None  # "Only in Lately": new events never leave Lately.
    elif default and any(b.id == default["account_id"] for b in bound):
        target = WriteTarget(default["account_id"], default["external_id"])
    elif bound:
        target = WriteTarget(bound[0].id, "primary")
    return bound, target
