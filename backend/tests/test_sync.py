"""Google sync, "Accept change?" cards, and events from every source."""

import io
import wave
from datetime import datetime, timedelta, timezone

import pytest

import config
import sync
from agent_tools import Turn, build_tools

TZ = "America/Toronto"
MINE = {"sam@example.com": {"accessRole": "owner", "primary": True}}
CAL = "sam@example.com"
DAY = (datetime.now(timezone.utc) + timedelta(days=10)).date()
# A Monday at least a week away, for repeating events.
MONDAY = DAY + timedelta(days=(7 - DAY.weekday()) % 7)


def at(hour, day=DAY, minute=0):
    return f"{day}T{hour:02d}:{minute:02d}:00+00:00"


def agenda(client, day=DAY, days=1, tz="UTC"):
    reply = client.get("/api/agenda", params={"date": str(day), "days": days, "timezone": tz})
    assert reply.status_code == 200, reply.text
    return reply.json()["items"]


def cards(client):
    return client.get("/api/inbox").json()["items"]


def google_params(client, **extra):
    account = client.get("/api/accounts").json()["accounts"][0]["id"]
    return {"calendar_id": CAL, "account_id": account, "timezone": "UTC", **extra}


def test_first_sync_then_only_changes(client, connect, db):
    mine = connect(CAL, MINE)
    mine.add(CAL, "Lecture", at(15), at(16))
    assert [i["title"] for i in agenda(client)] == ["Lecture"]
    mine.add(CAL, "Lab", at(17), at(18))
    assert [i["title"] for i in agenda(client)] == ["Lecture", "Lab"]
    assert mine.lists == ["full", "changes"]
    assert cards(client) == []  # new events just appear
    # Google drops the token: everything is read again and nothing doubles.
    mine.expired = True
    assert len(agenda(client)) == 2 and len(db.rows("events")) == 2
    # Beyond the synced window it asks Google.
    far = DAY + timedelta(days=500)
    mine.add(CAL, "Graduation", at(15, far), at(16, far))
    assert [i["title"] for i in agenda(client, far)] == ["Graduation"]
    assert mine.lists[-1] == "live"


def test_outside_change_waits_for_a_yes(client, connect):
    mine = connect(CAL, MINE)
    event = mine.add(CAL, "Lecture", at(15), at(16))
    agenda(client)
    mine.change(CAL, event, start={"dateTime": at(18)}, end={"dateTime": at(19)})
    assert agenda(client)[0]["start"] == at(15)  # Lately's copy waits
    mine.change(CAL, event, start={"dateTime": at(20)}, end={"dateTime": at(21)})
    agenda(client)
    [card] = cards(client)  # the newer change updates the same card
    assert card["kind"] == "outside_change" and card["payload"]["applied"] is False
    assert (card["payload"]["from"], card["payload"]["to"]) == (at(15), at(20))
    assert client.post(f"/api/inbox/{card['id']}/accept").status_code == 200
    assert agenda(client)[0]["start"] == at(20)
    assert cards(client) == []
    assert client.post(f"/api/inbox/{card['id']}/accept").status_code == 409


def test_put_it_back_restores_google(client, connect):
    mine = connect(CAL, MINE)
    moved, deleted = mine.add(CAL, "Lecture", at(15), at(16)), mine.add(CAL, "Lab", at(17), at(18))
    agenda(client)
    mine.change(CAL, moved, start={"dateTime": at(20)}, end={"dateTime": at(21)})
    mine.remove(CAL, deleted)
    assert [i["title"] for i in agenda(client)] == ["Lecture", "Lab"]
    waiting = cards(client)
    assert sorted(c["title"] for c in waiting) == ['"Lab" was deleted', '"Lecture" changed']
    for card in waiting:
        assert client.post(f"/api/inbox/{card['id']}/dismiss").status_code == 200
    assert mine.store[CAL][moved]["start"]["dateTime"] == at(15)
    assert mine.store[CAL][deleted]["summary"] == "Lab"
    assert len(agenda(client)) == 2 and cards(client) == []


def test_read_only_changes_are_applied_and_only_announced(client, connect):
    club = connect("sam@club.example", {"sam@club.example": {"accessRole": "owner", "primary": True}, "events@club.example": {"accessRole": "reader"}})
    event = club.add("events@club.example", "Club night", at(15), at(16))
    agenda(client)
    club.change("events@club.example", event, location="Room 5")
    assert agenda(client)[0]["location"] == "Room 5"
    assert cards(client)[0]["payload"]["applied"] is True


def test_cal_s_own_changes_and_undo_raise_no_cards(client, connect):
    mine = connect(CAL, MINE)
    made = client.post("/api/events", json={"title": "Gym", "start": at(9), "end": at(10), "timezone": "UTC"}).json()
    [item] = agenda(client)
    assert item["source"]["calendarName"] == CAL and item["source"]["writable"]
    edited = client.put(f"/api/events/{item['id']}", params=google_params(client),
                        json={"title": "Gym", "start": at(11), "end": at(12)})
    assert edited.status_code == 200, edited.text
    assert agenda(client)[0]["start"] == at(11)
    client.post(f"/api/actions/{edited.json()['action_id']}/undo")
    assert agenda(client)[0]["start"] == at(9)
    gone = client.delete(f"/api/events/{item['id']}", params=google_params(client)).json()
    assert agenda(client) == []
    client.post(f"/api/actions/{gone['action_id']}/undo")
    assert [i["title"] for i in agenda(client)] == ["Gym"]
    client.post(f"/api/actions/{made['action_id']}/undo")
    assert agenda(client) == [] and mine.store[CAL] == {}
    assert cards(client) == []


def test_google_series_one_card_and_whole_series_delete(client, connect):
    mine = connect(CAL, MINE)
    weekly = mine.add(CAL, "Seminar", at(15, MONDAY), at(16, MONDAY), recurrence=["RRULE:FREQ=WEEKLY;COUNT=5"])
    assert len(agenda(client, MONDAY, 42)) == 5
    mine.change(CAL, weekly, location="Hall B")
    agenda(client)
    [card] = cards(client)
    assert "5 times" in card["title"]
    client.post(f"/api/inbox/{card['id']}/accept")
    items = agenda(client, MONDAY, 42)
    assert {i["location"] for i in items} == {"Hall B"} and all(i["repeats"] for i in items)
    one = client.delete(f"/api/events/{items[1]['id']}", params=google_params(client))
    assert one.status_code == 200, one.text
    assert len(agenda(client, MONDAY, 42)) == 4
    client.delete(f"/api/events/{items[0]['id']}", params=google_params(client, series=True))
    assert agenda(client, MONDAY, 42) == [] and cards(client) == []


def test_all_day_events_stay_on_their_day(client, connect):
    mine = connect(CAL, MINE)
    mine.add(CAL, "Holiday", str(DAY), str(DAY + timedelta(days=1)))
    for tz in (TZ, "Asia/Tokyo", "Pacific/Auckland"):
        assert [i["start"] for i in agenda(client, DAY, tz=tz)] == [str(DAY)], tz
        assert agenda(client, DAY - timedelta(days=1), tz=tz) == [] == agenda(client, DAY + timedelta(days=1), tz=tz), tz


def test_events_survive_when_google_needs_a_new_sign_in(client, connect, db):
    connect(CAL, MINE).add(CAL, "Lecture", at(15), at(16))
    agenda(client)
    db.rows("calendar_accounts")[0]["status"] = "needs_reconnect"
    [item] = agenda(client)
    reply = client.put(f"/api/events/{item['id']}", params=google_params(client), json={"title": "X", "start": at(1), "end": at(2)})
    assert reply.status_code == 409


def test_sync_trouble_falls_back_to_google(client, connect, monkeypatch):
    mine = connect(CAL, MINE)
    mine.add(CAL, "Lecture", at(15), at(16))

    async def broken(*_):
        raise RuntimeError("store is down")
    monkeypatch.setattr(sync, "_sync_calendar", broken)
    assert [i["title"] for i in agenda(client)] == ["Lecture"]


# --- Lately's own events --------------------------------------------------------

def test_cal_only_events_count_as_clashes(client):
    event = {"title": "Read", "start": at(20), "end": at(21), "timezone": "UTC"}
    assert client.post("/api/events", json=event).status_code == 200
    assert client.post("/api/events", json={**event, "title": "Run"}).status_code == 409
    assert client.post("/api/events", json={**event, "end": at(19)}).status_code == 422


def test_repeating_cal_event_one_meeting_at_a_time(client, db):
    client.post("/api/events", json={"title": "Piano", "start": at(15, MONDAY), "end": at(16, MONDAY), "timezone": "UTC",
                                     "recurrence": ["RRULE:FREQ=WEEKLY;COUNT=4"]})
    items = agenda(client, MONDAY, 42)
    assert len(items) == 4
    cal = {"account_id": "cal", "timezone": "UTC"}
    moved = client.put(f"/api/events/{items[1]['id']}", params=cal, json={
        "title": "Piano", "start": at(18, MONDAY + timedelta(days=7)), "end": at(19, MONDAY + timedelta(days=7))})
    assert moved.status_code == 200, moved.text
    assert [i["start"][11:13] for i in agenda(client, MONDAY, 42)] == ["15", "18", "15", "15"]
    client.post(f"/api/actions/{moved.json()['action_id']}/undo")
    assert [i["start"][11:13] for i in agenda(client, MONDAY, 42)] == ["15"] * 4
    skipped = client.delete(f"/api/events/{items[2]['id']}", params=cal).json()
    assert len(agenda(client, MONDAY, 42)) == 3
    client.post(f"/api/actions/{skipped['action_id']}/undo")
    assert len(agenda(client, MONDAY, 42)) == 4
    client.delete(f"/api/events/{items[0]['id']}", params={**cal, "series": True})
    assert db.rows("events") == []


@pytest.mark.parametrize("with_google", [True, False])
def test_schedule_import(client, db, connect, with_google):
    if with_google:
        connect(CAL, MINE)
    db.rows("conversations").append({"id": "c1", "user_id": "user-1", "title": "Import", "messages": [], "pending_schedule": {
        "missing": [], "classes": [{"name": "CS 101", "days": ["Monday", "Wednesday"], "start_time": "10:00", "end_time": "11:00",
                                    "location": "A1", "start_date": str(MONDAY), "end_date": str(MONDAY + timedelta(days=13))}]}})
    done = client.post("/api/schedule/c1/import", params={"timezone": TZ})
    assert done.status_code == 200, done.text
    assert done.json()["created"] == 2 and len(done.json()["action_ids"]) == 2
    assert ("Google Calendar" in done.json()["message"]) is with_google
    assert len(agenda(client, MONDAY, 14, TZ)) == 4
    for action in done.json()["action_ids"]:
        assert client.post(f"/api/actions/{action}/undo").status_code == 200
    assert agenda(client, MONDAY, 14, TZ) == []


# --- Apple Calendar, memory, voice, push -------------------------------------

def test_phone_calendars_are_kept_read_only(client, connect):
    connect(CAL, MINE)
    event = {"id": "ev", "title": "Dentist", "start": at(9), "end": at(10)}
    trip = {"id": "trip", "title": "Trip", "start": str(DAY), "end": str(DAY + timedelta(days=1)), "all_day": True}
    body = {"start": at(0), "end": at(23), "calendars": [
        {"id": "home", "name": "Home", "events": [event, trip]}, {"id": "dup", "name": CAL, "events": [event]}]}
    sent = client.post("/api/accounts/device/events", json=body)
    assert sent.status_code == 200, sent.text
    assert sent.json() == {"calendars": 1, "events": 2}  # Google's own copy of its calendar wins
    items = agenda(client)
    assert {(i["title"], i["source"]["type"], i["source"]["writable"]) for i in items} == {("Dentist", "device", False), ("Trip", "device", False)}
    clash = client.post("/api/events", json={"title": "Run", "start": at(9), "end": at(10), "timezone": "UTC"})
    assert "Dentist" in clash.json()["detail"]["reason"]
    dentist = next(i for i in items if i["title"] == "Dentist")
    assert client.put(f"/api/events/{dentist['id']}", params={"account_id": dentist["source"]["accountId"], "calendar_id": "home"},
                      json={"title": "X", "start": at(1), "end": at(2)}).status_code == 403
    client.post("/api/accounts/device/events", json={**body, "calendars": [{"id": "home", "name": "Home", "events": [{**event, "title": "Doctor"}]}]})
    assert [i["title"] for i in agenda(client)] == ["Doctor"]
    assert client.delete("/api/accounts/device").json() == {"removed": True}
    assert agenda(client) == []


def test_forgetting_a_fact(client, db):
    db.rows("profiles").append({"user_id": "user-1", "facts": ["Likes tea", "Runs on Sundays"]})
    facts = client.get("/api/memory").json()
    assert [f["fact"] for f in facts] == ["Runs on Sundays", "Likes tea"]
    assert client.delete(f"/api/memory/{facts[0]['id']}").status_code == 200
    assert [f["fact"] for f in client.get("/api/memory").json()] == ["Likes tea"]
    assert client.delete(f"/api/memory/{facts[0]['id']}").status_code == 404


def test_voice_clip_becomes_words(client, monkeypatch):
    import av

    import routes.voice as voice
    out = io.BytesIO()
    with av.open(out, "w", format="ipod") as clip:  # .m4a, like the iPhone records
        stream = clip.add_stream("aac", rate=44100, layout="stereo")
        frame = av.AudioFrame(format="fltp", layout="stereo", samples=44100)
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        frame.sample_rate = 44100
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            clip.mux(packet)
    heard = {}

    async def transcribe(wav):
        with wave.open(io.BytesIO(wav)) as sound:
            heard.update(rate=sound.getframerate(), channels=sound.getnchannels(), seconds=sound.getnframes() / sound.getframerate())
        return "gym at seven"
    monkeypatch.setattr(voice, "transcribe", transcribe)
    reply = client.post("/api/voice", files={"file": ("voice.m4a", out.getvalue(), "audio/m4a")})
    assert reply.json() == {"text": "gym at seven"}
    assert (heard["rate"], heard["channels"]) == (16000, 1) and 0.9 < heard["seconds"] < 1.2
    assert client.post("/api/voice", files={"file": ("voice.m4a", b"nope", "audio/m4a")}).status_code == 422


def test_google_push_notice_syncs_and_needs_our_token(client, connect, monkeypatch, db):
    monkeypatch.setattr(config, "PUBLIC_API_URL", "https://cal.example")
    mine = connect(CAL, MINE)
    agenda(client)
    [(watched, body)] = mine.watched
    assert watched == CAL and body["address"] == "https://cal.example/api/google/changes"
    mine.add(CAL, "Lecture", at(15), at(16))
    headers = {"X-Goog-Channel-ID": body["id"], "X-Goog-Channel-Token": body["token"], "X-Goog-Resource-State": "exists"}
    assert client.post("/api/google/changes", headers={**headers, "X-Goog-Channel-Token": "guess"}).status_code == 403
    assert db.rows("events") == []
    assert client.post("/api/google/changes", headers=headers).status_code == 204
    assert [e["title"] for e in db.rows("events")] == ["Lecture"]
    assert len(mine.watched) == 1  # not watched twice


# --- Nico's tools ------------------------------------------------------------

def test_nico_works_with_every_kind_of_event(client, connect, monkeypatch):
    import llm
    import routes.chat as chat

    mine = connect(CAL, MINE)
    mine.add(CAL, "Lecture", at(15), at(16))
    client.post("/api/events", json={"title": "Read", "start": at(20), "end": at(21), "timezone": "UTC", "calendar": "cal"})
    client.post("/api/tasks", json={"title": "Essay"})
    seen = {}

    def fake_agent(_instruction, _message, tools):
        do = {tool.__name__: tool for tool in tools}
        assert "error" in do["update_event"]("e1", title="X")  # ids must be looked up first
        events = {e["title"]: e["id"] for e in do["get_schedule"](str(DAY))["events"]}
        seen["events"] = set(events)
        seen["free"] = do["find_free_time"](str(DAY), 60, earliest="14:00", latest="18:00")["free"]
        seen["clash"] = do["create_event"]("Run", at(15), at(16))
        do["update_event"](events["Lecture"], start_time=at(17))
        do["delete_event"](events["Read"])
        do["update_task"](do["list_tasks"]()["tasks"][0]["id"], done=True)
        return "All set."

    monkeypatch.setattr(chat, "run_agent", fake_agent)
    monkeypatch.setattr(llm, "complete", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    reply = client.post("/api/chat", json={"message": "tidy up", "timezone": "UTC"})
    assert reply.status_code == 200, reply.text
    assert seen["events"] == {"Lecture", "Read"}
    assert [(g["from"][-5:], g["to"]) for g in seen["free"]] == [("14:00", "15:00"), ("16:00", "18:00")]
    assert seen["clash"]["needs_confirmation"] and "Lecture" in seen["clash"]["concern"]
    assert [(c["kind"], c["action"], c["title"]) for c in reply.json()["cards"]] == [
        ("event", "update", "Lecture"), ("event", "delete", "Read"), ("task", "update", "Essay")]
    [moved] = agenda(client)
    assert (moved["start"], moved["end"]) == (at(17), at(18))
    for action in reversed(reply.json()["action_ids"]):
        assert client.post(f"/api/actions/{action}/undo").status_code == 200
    assert [(i["title"], i["start"]) for i in agenda(client)] == [("Lecture", at(15)), ("Read", at(20))]
    assert cards(client) == []


def test_tools_have_plain_names():
    assert [t.__name__ for t in build_tools(Turn(None, TZ))] == [
        "forget_message", "propose_plan", "answer_plan",
        "get_schedule", "find_free_time", "create_event", "update_event", "delete_event",
        "list_tasks", "add_task", "update_task", "block_time", "delete_task"]


def test_a_timed_to_do_counts_as_a_clash(client):
    client.post("/api/tasks", json={"title": "Call Grandma", "due_at": at(19, minute=30)})
    client.post("/api/tasks", json={"title": "Essay", "due_at": at(23, minute=59)})
    event = {"title": "Movie", "start": at(19), "end": at(21), "timezone": "UTC"}
    clash = client.post("/api/events", json=event)
    assert clash.status_code == 409 and "Call Grandma" in clash.json()["detail"]["reason"]
    assert client.post("/api/events", json={**event, "confirmed": True}).status_code == 200
    late = {"title": "Late show", "start": at(23), "end": at(23, minute=59) , "timezone": "UTC"}
    assert client.post("/api/events", json=late).status_code == 200


def test_nico_reads_an_attached_photo(client, db, monkeypatch):
    import llm
    import routes.chat as chat

    seen = {}

    def fake_agent(instruction, message, tools, images=None):
        seen.update(instruction=instruction, message=message, images=images)
        return "I see a concert on Friday at 8 PM. Add it?"
    monkeypatch.setattr(chat, "run_agent", fake_agent)
    monkeypatch.setattr(llm, "complete", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    reply = client.post("/api/chat/attachment", files={"file": ("poster.jpg", b"jpeg", "image/jpeg")}, data={"timezone": TZ})
    assert reply.status_code == 200, reply.text
    assert seen["images"] == ["data:image/jpeg;base64,anBlZw=="] and "attached" in seen["instruction"]
    saved = db.rows("conversations")[0]["messages"]
    assert saved[0]["text"] == "[shared poster.jpg]" and saved[0]["image_url"].startswith("data:image/jpeg")
    follow = client.post("/api/chat/attachment", files={"file": ("a.heic", b"x", "image/heic")})
    assert follow.status_code == 415
