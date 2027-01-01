from datetime import datetime
from zoneinfo import ZoneInfo

import proactive

TZ = "America/Toronto"
NOW = datetime(2026, 12, 18, 9, 0, tzinfo=ZoneInfo(TZ))


def event(title, start, end, **extra):
    return {"id": title, "kind": "event", "title": title, "start": start, "end": end, "allDay": False, **extra}


def test_conflicts_count_linked_copies_once():
    items = [
        event("Lab", "2026-12-18T10:00:00-05:00", "2026-12-18T12:00:00-05:00"),
        event("Lab", "2026-12-18T10:00:00-05:00", "2026-12-18T12:00:00-05:00"),  # same event, second calendar
        event("Club", "2026-12-18T11:30:00-05:00", "2026-12-18T12:30:00-05:00"),
        event("Lunch", "2026-12-18T12:30:00-05:00", "2026-12-18T13:00:00-05:00"),
    ]
    conflicts = proactive.find_conflicts(items, TZ)
    assert [(c["first"]["title"], c["second"]["title"]) for c in conflicts] == [("Lab", "Club")]


def test_deadline_risk_proposes_first_free_block():
    tasks = [{"id": "t1", "title": "Essay", "status": "open", "due_at": "2026-12-19T17:00:00-05:00",
              "estimate_minutes": 90, "block_event_id": None}]
    items = [event("Class", "2026-12-18T09:00:00-05:00", "2026-12-18T11:00:00-05:00")]
    risks = proactive.deadlines_at_risk(tasks, items, NOW, TZ)
    assert risks[0]["proposed_blocks"] == [{"start": "2026-12-18T11:00:00-05:00", "end": "2026-12-18T12:30:00-05:00"}]


def test_blocked_or_far_tasks_are_not_at_risk():
    tasks = [
        {"id": "a", "title": "A", "status": "open", "due_at": "2026-12-19T17:00:00-05:00", "block_event_id": "e"},
        {"id": "b", "title": "B", "status": "open", "due_at": "2026-12-28T17:00:00-05:00", "block_event_id": None},
        {"id": "c", "title": "C", "status": "done", "due_at": "2026-12-19T17:00:00-05:00", "block_event_id": None},
    ]
    assert proactive.deadlines_at_risk(tasks, [], NOW, TZ) == []


def test_free_evening_and_brief_line():
    items = [event("Gym", "2026-12-18T16:00:00-05:00", "2026-12-18T17:00:00-05:00")]
    brief = proactive.build_brief(items, [], NOW, TZ, "J")
    assert brief["free_evening"] is True
    assert brief["greeting"] == "Good morning, J!"
    assert proactive.brief_line(brief) == "1 event today. Next up: Gym at 4:00 PM. Your evening is free."
    busy = items + [event("Dinner", "2026-12-18T19:00:00-05:00", "2026-12-18T20:00:00-05:00")]
    assert proactive.build_brief(busy, [], NOW, TZ)["free_evening"] is False


def test_alert_policy_matches_decision():
    assert proactive.ALERT_POLICY["conflict"] == proactive.INSTANT
    assert proactive.ALERT_POLICY["deadline_risk"] == proactive.INSTANT
    assert proactive.ALERT_POLICY["free_evening"] == proactive.BRIEF


def at(hour, minute=0):
    return datetime(2026, 12, 18, hour, minute, tzinfo=ZoneInfo(TZ))


DAY = [
    event("Design review", "2026-12-18T10:00:00-05:00", "2026-12-18T10:45:00-05:00"),
    event("Dentist", "2026-12-18T15:00:00-05:00", "2026-12-18T15:30:00-05:00", location="12 King St"),
]


def test_nico_sleeps_in_quiet_hours_and_gets_drowsy_before():
    assert proactive.nico_moment(DAY, [], at(7, 30), TZ)["mood"] == "sleep"
    assert proactive.nico_moment(DAY, [], at(20, 15), TZ)["mood"] == "drowsy"
    assert proactive.nico_moment(DAY, [], at(23), TZ, quiet_start="23:30", quiet_end="07:00")["mood"] == "drowsy"


def test_nico_follows_the_day():
    assert proactive.nico_moment(DAY, [], at(8, 30), TZ, "Mia Chen")["line"] == "Morning, Mia!"
    assert proactive.nico_moment(DAY, [], at(9, 50), TZ)["mood"] == "ready"
    focus = proactive.nico_moment(DAY, [], at(10, 10), TZ)
    assert (focus["mood"], focus["line"], focus["next_event"]["now"]) == ("focus", "Shh, Design review", True)
    assert proactive.nico_moment(DAY, [], at(14, 52), TZ)["mood"] == "run"  # has a place to go
    idle = proactive.nico_moment(DAY, [], at(12), TZ)
    assert idle["mood"] is None and idle["next_event"]["label"] == "Dentist at 3:00"


def test_nico_cheers_when_every_todo_is_done_and_warns_on_clash():
    tasks = [{"id": "a", "title": "A", "status": "done", "due_at": "2026-12-18T17:00:00-05:00"},
             {"id": "b", "title": "B", "status": "done", "due_at": "2026-12-18T19:00:00-05:00"}]
    happy = proactive.nico_moment(DAY, tasks, at(16), TZ)
    assert happy["mood"] == "happy" and happy["todo"] == {"done": 2, "total": 2, "left": 0}
    clash = DAY + [event("Haircut", "2026-12-18T15:15:00-05:00", "2026-12-18T16:00:00-05:00")]
    assert proactive.nico_moment(clash, [], at(12), TZ)["mood"] == "clash"
