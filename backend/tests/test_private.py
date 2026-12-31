"""What Dado never remembers."""

import json
from types import SimpleNamespace

import pytest

import private
from tests.conftest import USER


@pytest.mark.parametrize("fact", [
    "Card is 4111 1111 1111 1111", "Pays with 4111111111111111", "Phone number is 416-555-0199", "Call Mom at (416) 555-0199",
    "Reachable at +44 20 7946 0958", "Dad's number: 555-0199", "Lives at 123 Main St", "Lives at 45B Old Mill Road, unit 3",
    "Works at 1600 5th Avenue", "Postal code M5V 2T6", "Home address is the red house by the park", "Student number is 1004567890",
    "SIN is 123 456 789", "Locker code is 4471", "Wifi password: hunter2", "Email is sam@example.com", "Passport number is AB123456"])
def test_never_remembered(fact):
    assert not private.may_remember(fact)


@pytest.mark.parametrize("fact", [
    "Lives in Toronto", "Runs 5 km on Sundays", "Has a 30 minute drive to work", "Takes CS 101 in 2026", "Free after 7:30 PM",
    "Therapy on Thursdays", "Walks 20 minutes each way", "Likes the court near campus", "Trip from 2026-12-20 to 2027-01-04",
    "Has 2 kids", "Studies 10 to 12 on weekdays", "Prefers 90 minute sessions", "Follows the dress code: casual"])
def test_still_remembered(fact):
    assert private.may_remember(fact)


def test_facts_and_saved_chats(client, db, monkeypatch):
    import routes.chat as chat
    db.rows("profiles").append({"user_id": USER.id, "facts": ["Lives at 9 Old Mill Road", "Likes tea"]})  # from before
    seen = []
    monkeypatch.setattr(chat, "run_agent", lambda instruction, *a, **k: seen.append(instruction) or "Saved your spot.")
    monkeypatch.setattr(chat.llm, "complete", lambda *a, **k: SimpleNamespace(
        content=json.dumps({"facts": ["Phone is 416-555-0199", "Has therapy on Thursdays", 7]})))
    client.post("/api/chat", json={"message": "therapy thursdays, my number is 416-555-0199", "timezone": "UTC"})
    assert "Old Mill" not in seen[0]
    assert db.rows("profiles")[0]["facts"] == ["Likes tea", "Has therapy on Thursdays"]
    assert "0199" not in json.dumps(db.tables, default=str)
