import os
import sys
from pathlib import Path

from cryptography.fernet import Fernet

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update({
    "MUSE_API_KEY": "test-key",
    "SUPABASE_URL": "https://example.supabase.co",
    "SUPABASE_PUBLISHABLE_KEY": "publishable",
    "SUPABASE_SECRET_KEY": "secret",
    "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    "GOOGLE_CLIENT_ID": "web-client",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import accounts  # noqa: E402
import alerts  # noqa: E402
import calendar_assist  # noqa: E402
import chatbot  # noqa: E402
import habits  # noqa: E402
import planner  # noqa: E402
import store  # noqa: E402
import supabase_store  # noqa: E402
import sync  # noqa: E402
from routes import accounts as accounts_routes, brief as brief_routes, device_calendar, google_push  # noqa: E402
from supabase_store import AuthUser  # noqa: E402
from tests.fakes import FakeGoogle, FakeSupabase  # noqa: E402

USER = AuthUser(id="user-1", email="j@example.edu", token="jwt")


@pytest.fixture
def db(monkeypatch):
    fake = FakeSupabase()
    # Sync remembers things between requests; each test starts fresh and never waits.
    for memory in (sync._locks, sync._synced_at, sync._own, alerts._locks, habits._cache):
        memory.clear()
    monkeypatch.setattr(sync, "SYNC_EVERY", 0)
    for module in (supabase_store, accounts, store, sync, accounts_routes, brief_routes, device_calendar, google_push, alerts, planner, habits):
        if hasattr(module, "rest"):
            monkeypatch.setattr(module, "rest", fake.rest)
        if hasattr(module, "admin_rest"):
            monkeypatch.setattr(module, "admin_rest", fake.admin_rest)
    return fake


@pytest.fixture
def google(monkeypatch):
    """Google accounts keyed by access token 'tok-<email>'."""
    registry: dict[str, FakeGoogle] = {}

    def service(self):
        return registry[self.credentials.token.removeprefix("tok-")]

    async def email(access_token):
        return access_token.removeprefix("tok-")

    monkeypatch.setattr(calendar_assist.BoundAccount, "service", service)
    monkeypatch.setattr(accounts, "google_account_email", email)
    return registry


@pytest.fixture
def client(db, google):
    chatbot.app.dependency_overrides[supabase_store.current_user] = lambda: USER
    yield TestClient(chatbot.app)
    chatbot.app.dependency_overrides.clear()


@pytest.fixture
def connect(client, google):
    def run(email, calendars):
        google[email] = FakeGoogle(email, calendars)
        response = client.post("/api/accounts/google/token", json={
            "access_token": f"tok-{email}", "refresh_token": "refresh", "expires_in": 3600})
        assert response.status_code == 200, response.text
        return google[email]
    return run
