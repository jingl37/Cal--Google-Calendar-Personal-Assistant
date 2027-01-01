"""Ideas for free time."""

from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace

import ideas
from tests.conftest import USER
from tests.test_sync import CAL, MINE

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)  # a Wednesday
HOURS = (time(8), time(21))


def busy(day, start, end):
    return {"id": f"{day}{start}", "kind": "event", "title": "Busy", "start": f"2026-12-{day}T{start}:00+00:00", "end": f"2026-12-{day}T{end}:00+00:00"}


def slots(items, now=NOW, hours=HOURS):
    return [f"{s:%a %H:%M}-{e:%H:%M}" for s, e in ideas.free_slots(items, now, "UTC", hours)]


def test_best_free_time():
    assert slots([]) == ["Wed 17:00-21:00", "Fri 17:00-21:00", "Sat 10:00-21:00"]
    # Some air around events, and an evening with no real room is skipped.
    assert slots([busy(16, "16:00", "17:10"), busy(18, "18:00", "20:00")])[0] == "Wed 17:45-21:00"
    assert not any(s.startswith("Fri") for s in slots([busy(18, "18:00", "20:00")]))
    # Not in the next hour, and nothing in quiet hours.
    [(start, _), *_] = ideas.free_slots([], NOW.replace(hour=17, minute=20), "UTC", (time(8), time(22)))
    assert start == NOW.replace(hour=18, minute=30)
    assert not any(s.startswith("Wed") for s in slots([], NOW.replace(hour=20)))


def test_ideas_are_checked():
    free = ideas.free_slots([busy(16, "19:30", "21:00")], NOW, "UTC", HOURS)
    raw = [{"slot": 1, "title": "Film night", "why": "Cosy.", "start_time": "17:30", "minutes": 600}, {"slot": 1, "title": "Again"},
           {"slot": 9, "title": "Nowhere"}, {"slot": 2, "title": ""}, "junk", {"slot": 2, "title": "Bake bread", "minutes": "long", "start_time": "03:00"}]
    first, second = ideas.to_ideas(raw, free)
    assert (first["title"], second["title"]) == ("Film night", "Bake bread")
    assert first["start"][11:16] == "17:30" and datetime.fromisoformat(first["end"]) <= free[0][1]
    assert datetime.fromisoformat(second["start"]) == free[1][0]  # 3 AM isn't in the slot
    assert ideas.to_ideas(None, free) == []


def answer(monkeypatch, text):
    seen = []
    monkeypatch.setattr(ideas, "complete", lambda messages, **k: seen.append(messages[0]["content"]) or SimpleNamespace(content=text))
    return seen


def test_suggests_without_showing_the_calendar(client, connect, db, monkeypatch):
    mine = connect(CAL, MINE)
    start = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
    mine.add(CAL, "Secret meeting", start.isoformat(), (start + timedelta(hours=1)).isoformat())
    db.rows("profiles").append({"user_id": USER.id, "facts": ["Likes pottery"]})
    seen = answer(monkeypatch, '{"ideas":[{"slot":1,"title":"Try a pottery class","why":"You like it.","minutes":90}]}')
    result = client.post("/api/ideas", json={"timezone": "UTC", "seen": ["Go bowling"]}).json()
    [idea] = result["ideas"]
    assert "Likes pottery" in seen[0] and "Go bowling" in seen[0] and "Secret meeting" not in seen[0]
    # The app adds it like any other event, so Undo and calendars work as usual.
    added = client.post("/api/events", json={**{k: idea[k] for k in ("title", "start", "end")}, "timezone": "UTC"})
    assert added.status_code == 200 and added.json()["action_ids"]
    # That time is taken now.
    again = client.post("/api/ideas", json={"timezone": "UTC"}).json()["ideas"]
    assert all(i["start"] >= idea["end"] for i in again)


def test_unreadable_answer(client, monkeypatch):
    answer(monkeypatch, "Sorry, no.")
    assert client.post("/api/ideas", json={"timezone": "UTC"}).status_code == 503


def test_turned_down_ideas_are_one_line_you_can_forget(client, db):
    db.rows("profiles").append({"user_id": USER.id, "facts": ["Likes tea"]})
    for title in ("Karaoke", "Go bowling", "karaoke"):
        assert client.post("/api/ideas/turn-down", json={"title": title}).status_code == 200
    known = [f for f in client.get("/api/memory", params={"timezone": "UTC"}).json() if f["kind"] == "fact"]
    assert [f["fact"] for f in known] == ["Not into these ideas: Go bowling; karaoke", "Likes tea"]
    client.delete(f"/api/memory/{known[0]['id']}")
    assert db.rows("profiles")[0]["facts"] == ["Likes tea"]


def test_ideas_in_the_chat_join_the_conversation(client, db, monkeypatch):
    answer(monkeypatch, '{"ideas":[{"slot":1,"title":"Film night","why":"Cosy.","minutes":90}]}')
    first = client.post("/api/ideas", json={"timezone": "UTC", "chat": True}).json()
    assert first["response"] and [i["title"] for i in first["ideas"]] == ["Film night"]
    [saved] = db.rows("conversations")
    assert saved["id"] == first["conversation_id"] and "Film night (" in saved["messages"][1]["text"]
    client.post("/api/ideas", json={"timezone": "UTC", "chat": True, "conversation_id": saved["id"]})
    assert len(db.rows("conversations")) == 1 and len(db.rows("conversations")[0]["messages"]) == 4
