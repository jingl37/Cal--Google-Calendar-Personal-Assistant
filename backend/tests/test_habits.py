"""Habits noticed in the calendar."""

from datetime import datetime, timedelta, timezone

import habits
from tests.conftest import USER
from tests.test_sync import CAL, MINE

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)  # a Wednesday


def event(title, weeks_ago, weekday, hour=18, minutes=60, **extra):
    day = NOW - timedelta(days=NOW.weekday(), weeks=weeks_ago) + timedelta(days=weekday)
    start = day.replace(hour=hour)
    return {"id": f"{title}{weeks_ago}{weekday}{hour}", "kind": "event", "title": title, "allDay": False, "origin": "sync",
            "start": start.isoformat(), "end": (start + timedelta(minutes=minutes)).isoformat(),
            "source": {"type": "google", "writable": True}, **extra}


def texts(items):
    return [h["text"] for h in habits.find_habits(items, NOW, "UTC")]


def test_weekday_habit_with_its_time():
    items = [event(t, w, d) for w, t in ((1, "Gym"), (2, "gym w/ Alex"), (3, "GYM 💪"), (4, "Gym (2)")) for d in (1, 3)]
    [habit] = habits.find_habits(items, NOW, "UTC")
    assert habit["text"] == "Gym on Tuesdays and Thursdays, around 6 PM" and habit["minutes"] == 60


def test_wording():
    assert texts([event("Run", w, d, 7 if w % 2 else 10) for w in (1, 2, 3, 4) for d in range(5)]) == ["Run on weekdays, usually in the morning"]
    loose = [event("Swim", w, (w * 2 + n) % 7, 19) for w in range(1, 7) for n in (0, 3)]
    assert texts(loose) == ["Swim about 2 times a week, around 7 PM"]


def test_appointments_count_but_numbers_and_addresses_dont():
    assert texts([event("Therapy", w, 3, 15) for w in range(1, 6)]) == ["Therapy on Thursdays, around 3 PM"]
    assert texts([event("Dentist 416-555-0199, 12 King Street", w, 1) for w in range(1, 6)]) == ["Dentist on Tuesdays, around 6 PM"]


def test_not_habits():
    assert texts([event("Coffee", w, 1) for w in (1, 2)]) == []  # too few
    assert texts([event("Pottery", w, 1) for w in (5, 6, 7)]) == []  # stopped
    assert texts([event("Dinner", w, 1) for w in (1, 4, 7)]) == []  # too rare
    assert texts([event("Lecture", w, 1, repeats=True) for w in range(1, 6)]) == []  # already planned
    assert texts([event("Work on: Essay", w, 1, origin="block") for w in range(1, 6)]) == []
    assert texts([event("Home game", w, 1, source={"type": "google", "writable": False}) for w in range(1, 6)]) == []
    assert texts([event("Trip", w, 1, allDay=True) for w in range(1, 6)]) == []


def past(mine, title, hour=18, weekday=None):
    """Five weeks of something, on the same weekday."""
    now = datetime.now(timezone.utc)
    day = now + timedelta(days=(weekday - now.weekday()) % 7) if weekday is not None else now
    for week in range(1, 6):
        start = (day - timedelta(weeks=week)).replace(hour=hour, minute=0, second=0, microsecond=0)
        mine.add(CAL, title, start.isoformat(), (start + timedelta(hours=1)).isoformat())


def test_memory_lists_and_forgets_habits(client, connect, db):
    past(connect(CAL, MINE), "Climbing")
    db.rows("profiles").append({"user_id": USER.id, "facts": ["Likes tea"]})

    def known():
        return client.get("/api/memory", params={"timezone": "UTC"}).json()
    habit, fact = known()
    assert habit["kind"] == "habit" and habit["fact"].startswith("Climbing on ") and fact["fact"] == "Likes tea"
    gone = client.delete(f"/api/memory/{habit['id']}").json()
    assert [f["kind"] for f in known()] == ["fact"]
    assert "limbing" not in str(db.rows("action_log"))  # the name isn't kept either
    assert client.post(f"/api/actions/{gone['action_id']}/undo").status_code == 200
    assert len(known()) == 2


def test_dado_hears_about_habits(client, connect, monkeypatch):
    import llm
    import routes.chat as chat
    past(connect(CAL, MINE), "Climbing")
    seen = []
    monkeypatch.setattr(chat, "run_agent", lambda instruction, *a, **k: seen.append(instruction) or "Hi")
    monkeypatch.setattr(llm, "complete", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    client.post("/api/chat", json={"message": "hi", "timezone": "UTC"})
    assert "Climbing on " in seen[0]


def test_blocked_work_leaves_habit_time_free(client, connect, db):
    mine = connect(CAL, MINE)
    for weekday in range(7):
        past(mine, "Swim", 8, weekday)
    due = (datetime.now(timezone.utc) + timedelta(days=5)).replace(hour=23, minute=0)
    made = client.post("/api/tasks", params={"timezone": "UTC"}, json={
        "title": "Report", "committed": True, "estimate_minutes": 480, "due_at": due.isoformat()}).json()
    assert len(made["blocks"]) == 4
    assert not any(b["start"][11:13] == "08" for b in made["blocks"])
