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
    assert risks[0]["proposed_block"] == {"start": "2026-12-18T11:00:00-05:00", "end": "2026-12-18T12:30:00-05:00"}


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
