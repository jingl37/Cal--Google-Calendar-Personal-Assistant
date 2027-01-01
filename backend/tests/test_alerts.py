"""Notifications while the app is closed."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import alerts
import config
import push
from tests.conftest import USER
from tests.test_sync import CAL, MINE

NOON = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(days=1)
PHONE = "ExponentPushToken[phone-1]"


def at(hours):
    return (NOON + timedelta(hours=hours)).isoformat()


@pytest.fixture
def expo(client, db, monkeypatch):
    """Expo's push service, and a phone that has Lately."""
    sent = []

    async def post(path, body):
        assert path == "send"
        sent.extend(body)
        return [{"status": "ok", "id": f"t{len(sent)}"} for _ in body]
    monkeypatch.setattr(push, "_post", post)
    push._waiting.clear()
    db.rows("profiles").append({"user_id": USER.id, "timezone": "UTC", "display_name": "Sam", "reminders": True,
                                "morning_brief_time": "08:00:00", "quiet_start": "21:00:00", "quiet_end": "07:00:00"})
    assert client.post("/api/devices", json={"token": PHONE, "timezone": "UTC"}).json() == {"registered": True, "alerts": False}
    return sent


def look(now=NOON, last=None):
    asyncio.run(alerts.tick(last or now, now, look=True))


def test_a_clash_made_in_google_buzzes_once(client, connect, expo):
    mine = connect(CAL, MINE)
    mine.add(CAL, "Lecture", at(4), at(5))
    lab = mine.add(CAL, "Lab", at(8), at(9))
    look()
    assert expo == []
    # Someone moves Lab onto Lecture. Lately's copy waits for a yes, the alert doesn't.
    mine.change(CAL, lab, start={"dateTime": at(4)}, end={"dateTime": at(5)})
    look()
    look()
    [message] = expo
    assert message["to"] == PHONE and message["title"] == "You're double booked"
    assert "Lecture" in message["body"] and "4:00 PM" in message["body"] and message["data"] == {"url": "/inbox"}


def test_quiet_hours_hold_an_alert_and_a_fixed_one_never_goes(client, connect, expo):
    mine = connect(CAL, MINE)
    mine.add(CAL, "Lecture", at(22), at(23))
    lab = mine.add(CAL, "Lab", at(22), at(23))
    client.post("/api/tasks", json={"title": "Essay", "due_at": at(30), "estimate_minutes": 60})
    look(NOON + timedelta(hours=10))
    assert expo == [] and len(client.get("/api/inbox").json()["items"]) == 2
    mine.remove(CAL, lab)
    look(NOON + timedelta(hours=20))
    [message] = expo
    assert message["title"] == '"Essay" is due soon'


def test_weekly_clash_is_one_alert_and_the_open_app_is_not_buzzed(client, connect, expo, db):
    mine = connect(CAL, MINE)
    rule = ["RRULE:FREQ=DAILY;COUNT=5"]
    for title in ("Gym", "Choir"):
        mine.add(CAL, title, at(4), at(5), recurrence=rule)
    look()
    assert expo and expo[0]["title"] != ""
    keys = {row["payload"]["key"] for row in db.rows("inbox_items")}
    assert len(keys) == len(db.rows("inbox_items"))
    expo.clear()
    start = datetime.now(timezone.utc)
    for title in ("Call", "Lunch"):
        client.post("/api/events", json={"title": title, "start": (start + timedelta(minutes=1)).isoformat(),
                                         "end": (start + timedelta(minutes=9)).isoformat(), "timezone": "UTC", "confirmed": True})
    client.get("/api/home", params={"timezone": "UTC"})
    look(start)
    assert not any("Lunch" in m["body"] for m in expo)


def test_morning_brief_says_what_the_day_holds(client, connect, expo):
    mine = connect(CAL, MINE)
    mine.add(CAL, "Lecture", at(3), at(4))
    eight = NOON.replace(hour=8)
    asyncio.run(alerts.tick(eight - timedelta(minutes=2), eight - timedelta(minutes=1), look=False))
    asyncio.run(alerts.tick(eight - timedelta(minutes=1), eight, look=False))
    asyncio.run(alerts.tick(eight, eight + timedelta(minutes=1), look=False))
    [message] = expo
    assert message["title"] == "Good morning, Sam!" and "Next up: Lecture at 3:00 PM" in message["body"]


def test_brief_speaks_in_local_time(client, connect, expo, db):
    db.rows("profiles")[0]["timezone"] = "America/Toronto"
    connect(CAL, MINE).add(CAL, "Lecture", at(5), at(6))
    look(NOON)  # stores the event
    expo.clear()
    ten = NOON.replace(hour=14)
    asyncio.run(alerts.tick(ten - timedelta(hours=3), ten, look=False))
    assert "Lecture at 12:00 PM" in expo[0]["body"] or "Lecture at 1:00 PM" in expo[0]["body"]


def test_reminders_off_and_logged_out_phones_stay_silent(client, connect, expo, db):
    mine = connect(CAL, MINE)
    for title in ("Lecture", "Lab"):
        mine.add(CAL, title, at(4), at(5))
    db.rows("profiles")[0]["reminders"] = False
    look()
    db.rows("profiles")[0]["reminders"] = True
    client.request("DELETE", "/api/devices", json={"token": PHONE})
    look()
    assert expo == []


def test_a_phone_follows_whoever_signed_in_last(client, expo, db):
    db.rows("push_tokens")[0]["user_id"] = "someone-else"
    client.post("/api/devices", json={"token": PHONE})
    assert [r["user_id"] for r in db.rows("push_tokens")] == [USER.id]
    assert client.post("/api/devices", json={"token": "not a real token"}).status_code == 422


def test_refused_alert_is_kept_and_dead_phone_is_dropped(client, connect, expo, db, monkeypatch):
    mine = connect(CAL, MINE)
    for title in ("Lecture", "Lab"):
        mine.add(CAL, title, at(4), at(5))

    async def down(path, body):
        raise RuntimeError("Expo is down")
    working = push._post
    monkeypatch.setattr(push, "_post", down)
    look()
    monkeypatch.setattr(push, "_post", working)
    look()
    assert len(expo) == 1  # tried again

    async def receipts(path, body):
        return {body["ids"][0]: {"status": "error", "details": {"error": "DeviceNotRegistered"}}}
    monkeypatch.setattr(push, "_post", receipts)
    monkeypatch.setattr(push.time, "time", lambda: 9e9)
    asyncio.run(push.check_receipts())
    assert db.rows("push_tokens") == [] and push._waiting == []


def test_the_loop_runs_only_when_switched_on(monkeypatch):
    from fastapi.testclient import TestClient

    import chatbot
    ran = []

    async def fake():
        ran.append(1)
    monkeypatch.setattr(alerts, "run_forever", fake)
    with TestClient(chatbot.app) as c:
        c.get("/test")
    assert ran == []
    monkeypatch.setattr(config, "ALERTS_ENABLED", True)
    with TestClient(chatbot.app) as c:
        c.get("/test")
    assert ran == [1]
