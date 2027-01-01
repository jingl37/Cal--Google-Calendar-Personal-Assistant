"""Time blocking: automatic for committed to-dos, asks when a deadline is at risk."""

from datetime import datetime, time, timedelta, timezone

import pytest

import proactive
from agent_tools import Turn, build_tools
from tests.conftest import USER
from tests.test_sync import CAL, MINE

NOW = datetime(2026, 12, 14, 9, 5, tzinfo=timezone.utc)  # a Monday


def item(title, start, end):
    return {"id": title, "kind": "event", "title": title, "start": start, "end": end}


def spans(blocks):
    return [(b["start"][5:16], b["end"][11:16]) for b in blocks]


def test_long_work_is_split_over_days():
    busy = [item("Class", "2026-12-14T09:00:00+00:00", "2026-12-14T16:50:00+00:00")]
    blocks = proactive.plan_blocks(180, busy, NOW, NOW + timedelta(days=4), "UTC")
    assert spans(blocks) == [("12-14T17:00", "18:30"), ("12-15T08:00", "09:30")]
    assert spans(proactive.plan_blocks(90, [], NOW, NOW + timedelta(days=4), "UTC")) == [("12-14T09:15", "10:45")]


def test_tight_days_get_shorter_sessions_and_never_pass_the_deadline():
    until = NOW.replace(hour=15, minute=0)
    busy = [item("Class", "2026-12-14T11:00:00+00:00", "2026-12-14T12:00:00+00:00"),
            {"id": "t", "kind": "task", "status": "open", "title": "Call", "due": "2026-12-14T13:00:00+00:00"}]
    blocks = proactive.plan_blocks(180, busy, NOW, until, "UTC")
    assert proactive.planned_minutes(blocks) == 180
    for b in blocks:
        assert b["end"] <= until.isoformat()
        assert not ("T13:00" <= b["start"][10:16] < "T13:30") and not ("T11:00" <= b["start"][10:16] < "T12:00")
    # Not everything fits: as much as does, and the text says so.
    part = proactive.plan_blocks(600, busy, NOW, until, "UTC")
    assert 0 < proactive.planned_minutes(part) < 600
    title, body = proactive.risk_text({"task": {"title": "Essay"}, "minutes": 600, "proposed_blocks": part}, "UTC")
    assert "won't fit" in title and "of 10 h fits" in body


def test_work_stays_out_of_quiet_hours():
    assert proactive.work_hours({"quiet_start": "20:00", "quiet_end": "10:00"}) == (time(10), time(20))
    late = NOW.replace(hour=19, minute=30)
    assert spans(proactive.plan_blocks(60, [], late, late + timedelta(days=2), "UTC", (time(10), time(20)))) == [("12-15T10:00", "11:00")]


def due(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def add(client, **extra):
    reply = client.post("/api/tasks", params={"timezone": "UTC"}, json={"title": "Essay", "committed": True, "estimate_minutes": 180, "due_at": due(5), **extra})
    assert reply.status_code == 200, reply.text
    return reply.json()


@pytest.fixture(params=["google", "cal"])
def place(request, connect):
    """Blocks work the same on Google and with no account at all."""
    return connect(CAL, MINE) if request.param == "google" else None


def blocks(db):
    return [e for e in db.rows("events") if e["origin"] == "block"]


def undo(client, ids):
    for action in reversed(ids):
        reply = client.post(f"/api/actions/{action}/undo")
        assert reply.status_code == 200, reply.text


def test_committed_work_is_blocked_with_undo(client, db, place):
    made = add(client)
    assert made["ask"] is None and len(made["blocks"]) == 2 and made["task"]["blocked"]
    assert [b["title"] for b in blocks(db)] == ["Work on: Essay (1 of 2)", "Work on: Essay (2 of 2)"]
    if place:
        assert len(place.store[CAL]) == 2
    client.get("/api/agenda", params={"date": str(datetime.now(timezone.utc).date()), "days": 7})
    assert len(blocks(db)) == 2  # sync doesn't double them
    undo(client, made["action_ids"])
    assert blocks(db) == [] and db.rows("tasks") == []
    assert not place or place.store[CAL] == {}


def test_finishing_gives_the_time_back_and_undo_restores_it(client, db, place):
    task = add(client)["task"]
    done = client.patch(f"/api/tasks/{task['id']}", json={"status": "done"}).json()
    assert done["freed"] == 2 and blocks(db) == []
    undo(client, done["action_ids"])
    row = db.rows("tasks")[0]
    assert row["status"] == "open" and len(blocks(db)) == 2 and {b["link_group"] for b in blocks(db)} == {task["id"]}
    assert row["block_event_id"] in {b["id"] for b in blocks(db)}
    gone = client.delete(f"/api/tasks/{task['id']}").json()
    assert blocks(db) == []
    undo(client, gone["action_ids"])
    assert len(blocks(db)) == 2 and client.get("/api/tasks").json()["tasks"][0]["blocked"]


def test_changes_replan_only_when_they_must(client, db, place):
    task = add(client)["task"]
    before = {b["id"] for b in blocks(db)}
    later = client.patch(f"/api/tasks/{task['id']}", json={"due_at": due(7)}).json()
    assert later["blocks"] == [] and {b["id"] for b in blocks(db)} == before
    shorter = client.patch(f"/api/tasks/{task['id']}", params={"timezone": "UTC"}, json={"estimate_minutes": 60}).json()
    assert len(shorter["blocks"]) == 1 and [b["title"] for b in blocks(db)] == ["Work on: Essay"]
    off = client.patch(f"/api/tasks/{task['id']}", json={"committed": False}).json()
    assert off["freed"] == 1 and blocks(db) == [] and not off["task"]["blocked"]


def test_undoing_just_the_to_do_frees_its_time(client, db, place):
    made = add(client)
    assert client.post(f"/api/actions/{made['action_id']}/undo").status_code == 200
    assert blocks(db) == [] and db.rows("tasks") == []


def test_a_close_deadline_asks_first(client, db, place):
    made = add(client, due_at=due(1.9), estimate_minutes=60)
    assert made["blocks"] == [] and blocks(db) == [] and made["ask"]["can_block"]
    assert "Block" in made["ask"]["body"]
    client.get("/api/home", params={"timezone": "UTC"})
    assert len(client.get("/api/inbox").json()["items"]) == 1  # the app's own check doesn't add a second card
    # Something lands on the proposed time first: Lately offers another.
    card = client.get("/api/inbox").json()["items"][0]
    block = card["payload"]["proposed_blocks"][0]
    client.post("/api/events", json={"title": "Dentist", **block, "timezone": "UTC", "confirmed": True})
    assert client.post(f"/api/inbox/{card['id']}/accept").status_code == 409
    fresh = client.get("/api/inbox").json()["items"][0]
    assert fresh["id"] == card["id"] and fresh["payload"]["proposed_blocks"][0] != block
    yes = client.post(f"/api/inbox/{card['id']}/accept").json()
    assert len(blocks(db)) == 1 and client.get("/api/inbox").json()["items"] == []
    undo(client, yes["action_ids"])
    assert blocks(db) == []


def test_quick_to_dos_are_left_alone(client, db):
    client.post("/api/tasks", json={"title": "Buy milk", "due_at": due(1)})
    client.get("/api/home", params={"timezone": "UTC"})
    assert db.rows("inbox_items") == [] and blocks(db) == []


def test_nico_blocks_time_and_asks_when_close(client, db, connect):
    import anyio
    import calendar_assist
    calendar_assist.set_calendar_accounts([], None)

    async def go():
        turn = Turn(USER, "UTC")
        tools = {t.__name__: t for t in build_tools(turn)}

        def talk():
            far = tools["add_task"]("Essay", due(5), 180)
            near = tools["add_task"]("Lab report", due(1.9), 60)
            yes = tools["block_time"](near["added"]["id"])
            done = tools["update_task"](far["added"]["id"], done=True)
            return far, near, yes, done
        return await anyio.to_thread.run_sync(talk), turn
    (far, near, yes, done), turn = anyio.run(go)
    assert len(far["time_blocked"]) == 2 and "ask_first" in near and "time_blocked" not in near
    assert len(yes["time_blocked"]) == 1 and done["changed"]["status"] == "done"
    assert [b["title"] for b in blocks(db)] == ["Work on: Lab report"]
    assert client.get("/api/inbox").json()["items"] == []  # saying yes in chat clears the card
