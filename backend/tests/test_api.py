"""End-to-end API checks against in-memory Supabase and Google fakes."""

TZ = "America/Toronto"


def test_two_google_accounts_show_in_one_agenda(client, connect):
    personal = connect("sam@example.com", {"sam@example.com": {"accessRole": "owner", "primary": True}})
    club = connect("sam@club.example", {"sam@club.example": {"accessRole": "owner", "primary": True},
                                  "events@club.example": {"accessRole": "reader"}})
    personal.add("sam@example.com", "Dentist", "2026-12-18T09:00:00-05:00", "2026-12-18T10:00:00-05:00")
    club.add("events@club.example", "Club meeting", "2026-12-18T18:00:00-05:00", "2026-12-18T19:00:00-05:00")

    data = client.get("/api/accounts").json()
    assert [a["label"] for a in data["accounts"]] == ["Personal", "Club"]
    # Only the first account's primary calendar becomes the default.
    defaults = [c for a in data["accounts"] for c in a["calendars"] if c["is_default"]]
    assert [c["external_id"] for c in defaults] == ["sam@example.com"]

    agenda = client.get("/api/agenda", params={"date": "2026-12-18", "timezone": TZ}).json()
    titles = {i["title"]: i["source"] for i in agenda["items"]}
    assert set(titles) == {"Dentist", "Club meeting"}
    assert titles["Club meeting"]["writable"] is False
    assert titles["Dentist"]["writable"] is True


def test_hidden_calendar_drops_out_and_read_only_cannot_be_default(client, connect):
    club = connect("sam@club.example", {"sam@club.example": {"accessRole": "owner", "primary": True},
                                  "events@club.example": {"accessRole": "reader"}})
    club.add("events@club.example", "Club meeting", "2026-12-18T18:00:00-05:00", "2026-12-18T19:00:00-05:00")
    calendars = client.get("/api/accounts").json()["accounts"][0]["calendars"]
    reader = next(c for c in calendars if c["external_id"] == "events@club.example")

    assert client.patch(f"/api/calendars/{reader['id']}", json={"is_default": True}).status_code == 400
    client.patch(f"/api/calendars/{reader['id']}", json={"visible": False})
    agenda = client.get("/api/agenda", params={"date": "2026-12-18", "timezone": TZ}).json()
    assert agenda["items"] == []


def test_new_event_goes_to_cal_and_default_calendar_and_undo_removes_both(client, connect, db):
    personal = connect("sam@example.com", {"sam@example.com": {"accessRole": "owner", "primary": True}})
    response = client.post("/api/events", json={
        "title": "Study group", "start": "2026-12-18T15:00:00-05:00", "end": "2026-12-18T16:00:00-05:00",
        "timezone": TZ})
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(personal.store["sam@example.com"]) == 1
    assert db.rows("events")[0]["external_id"] == next(iter(personal.store["sam@example.com"]))

    agenda = client.get("/api/agenda", params={"date": "2026-12-18", "timezone": TZ}).json()
    assert [i["title"] for i in agenda["items"]] == ["Study group"]  # shown once, not twice

    assert client.post(f"/api/actions/{body['action_id']}/undo").json()["undone"] is True
    assert personal.store["sam@example.com"] == {}
    assert db.rows("events") == []


def test_overlap_needs_confirmation(client, connect):
    personal = connect("sam@example.com", {"sam@example.com": {"accessRole": "owner", "primary": True}})
    personal.add("sam@example.com", "Lecture", "2026-12-18T15:00:00-05:00", "2026-12-18T16:00:00-05:00")
    event = {"title": "Coffee", "start": "2026-12-18T15:30:00-05:00", "end": "2026-12-18T16:00:00-05:00", "timezone": TZ}
    clash = client.post("/api/events", json=event)
    assert clash.status_code == 409
    assert "Lecture" in clash.json()["detail"]["reason"]
    assert client.post("/api/events", json={**event, "confirmed": True}).status_code == 200


def test_editing_a_google_event_can_be_undone(client, connect):
    personal = connect("sam@example.com", {"sam@example.com": {"accessRole": "owner", "primary": True}})
    event_id = personal.add("sam@example.com", "Gym", "2026-12-18T07:00:00-05:00", "2026-12-18T08:00:00-05:00")
    account_id = client.get("/api/accounts").json()["accounts"][0]["id"]
    moved = client.put(f"/api/events/{event_id}", params={"calendar_id": "sam@example.com", "account_id": account_id, "timezone": TZ},
                       json={"title": "Gym", "start": "2026-12-18T17:00:00-05:00", "end": "2026-12-18T18:00:00-05:00"})
    assert moved.status_code == 200, moved.text
    assert personal.store["sam@example.com"][event_id]["start"]["dateTime"].startswith("2026-12-18T17")
    client.post(f"/api/actions/{moved.json()['action_id']}/undo")
    assert personal.store["sam@example.com"][event_id]["start"]["dateTime"].startswith("2026-12-18T07")


def test_cal_only_event_without_google(client, db):
    response = client.post("/api/events", json={
        "title": "Read", "start": "2026-12-18T20:00:00-05:00", "end": "2026-12-18T21:00:00-05:00", "timezone": TZ})
    assert response.status_code == 200, response.text
    assert response.json()["item"]["source"]["type"] == "cal"
    agenda = client.get("/api/agenda", params={"date": "2026-12-18", "timezone": TZ}).json()
    assert agenda["google_connected"] is False
    assert [i["title"] for i in agenda["items"]] == ["Read"]


def test_tasks_check_in_and_undo(client, db):
    task = client.post("/api/tasks", json={"title": "Problem set", "due_at": "2026-12-18T23:00:00-05:00"}).json()
    other = client.post("/api/tasks", json={"title": "Laundry"}).json()
    undo_add = other["action_id"]
    client.post(f"/api/actions/{undo_add}/undo")
    assert [t["title"] for t in client.get("/api/tasks").json()["tasks"]] == ["Problem set"]

    result = client.post("/api/tasks/check-in", json={"roll": [task["task"]["id"]], "timezone": TZ}).json()
    rolled = client.get("/api/tasks").json()["tasks"][0]
    assert rolled["due"].startswith("2026-12-19T23:00")
    client.post(f"/api/actions/{result['action_ids'][0]}/undo")
    assert client.get("/api/tasks").json()["tasks"][0]["due"].startswith("2026-12-18T23:00")

    done = client.patch(f"/api/tasks/{task['task']['id']}", json={"status": "done"}).json()
    assert done["task"]["status"] == "done"
    assert client.get("/api/tasks").json()["tasks"] == []


def test_deadline_risk_asks_before_blocking(client, connect, db, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    import planner
    import routes.brief as brief

    class FrozenNow(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 18, 9, 0, tzinfo=ZoneInfo(TZ))

    monkeypatch.setattr(brief, "datetime", FrozenNow)
    monkeypatch.setattr(planner, "datetime", FrozenNow)
    personal = connect("sam@example.com", {"sam@example.com": {"accessRole": "owner", "primary": True}})
    personal.add("sam@example.com", "Class", "2026-12-18T09:00:00-05:00", "2026-12-18T11:00:00-05:00")
    task = client.post("/api/tasks", json={"title": "Essay", "due_at": "2026-12-19T17:00:00-05:00",
                                           "estimate_minutes": 60}).json()["task"]

    first = client.get("/api/brief", params={"timezone": TZ}).json()
    assert [a["kind"] for a in first["new_alerts"]] == ["deadline_risk"]
    assert first["new_alerts"][0]["policy"] == "instant"
    assert client.get("/api/brief", params={"timezone": TZ}).json()["new_alerts"] == []  # raised once
    assert len(personal.store["sam@example.com"]) == 1  # nothing blocked without approval

    item = client.get("/api/inbox").json()["items"][0]
    accepted = client.post(f"/api/inbox/{item['id']}/accept")
    assert accepted.status_code == 200, accepted.text
    blocks = [e for e in personal.store["sam@example.com"].values() if e["summary"] == "Work on: Essay"]
    assert blocks[0]["start"]["dateTime"] == "2026-12-18T11:00:00-05:00"
    assert client.get("/api/tasks").json()["tasks"][0]["blocked"] is True
    assert client.get("/api/inbox").json()["items"] == []
    assert task["title"] == "Essay"


def test_removing_an_account(client, connect):
    connect("sam@example.com", {"sam@example.com": {"accessRole": "owner", "primary": True}})
    account_id = client.get("/api/accounts").json()["accounts"][0]["id"]
    assert client.get("/api/auth/google/status").json()["connected"] is True
    data = client.delete(f"/api/accounts/{account_id}").json()
    assert data["accounts"] == []
    assert client.get("/api/auth/google/status").json()["connected"] is False


def test_account_copied_from_old_table_gets_its_calendars(client, google, db):
    from tests.fakes import FakeGoogle
    import accounts
    google["sam@example.com"] = FakeGoogle("sam@example.com", {"sam@example.com": {"accessRole": "owner", "primary": True}})
    db.rows("calendar_accounts").append({"id": "acct-old", "user_id": "user-1", "provider": "google",
                                         "account_email": "sam@example.com", "label": "Personal", "status": "active",
                                         "color": "#7C6CF2", "created_at": "2026-08-20T00:00:00+00:00"})
    db.rows("calendar_account_secrets").append({"account_id": "acct-old", "user_id": "user-1",
                                                "encrypted_access_token": accounts._encrypt("tok-sam@example.com"),
                                                "token_expiry": "2099-01-01T00:00:00+00:00"})
    agenda = client.get("/api/agenda", params={"date": "2026-12-18", "timezone": TZ})
    assert agenda.status_code == 200
    calendars = client.get("/api/accounts").json()["accounts"][0]["calendars"]
    assert [(c["external_id"], c["is_default"]) for c in calendars] == [("sam@example.com", True)]


def test_home_shows_dado_and_bubbles(client, connect, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    import planner
    import routes.brief as brief

    class FrozenNow(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 18, 12, 0, tzinfo=ZoneInfo(TZ))

    monkeypatch.setattr(brief, "datetime", FrozenNow)
    monkeypatch.setattr(planner, "datetime", FrozenNow)
    personal = connect("sam@example.com", {"sam@example.com": {"accessRole": "owner", "primary": True}})
    personal.add("sam@example.com", "Lunch with Ana", "2026-12-18T12:10:00-05:00", "2026-12-18T13:00:00-05:00")
    client.post("/api/tasks", json={"title": "Water plants", "due_at": "2026-12-18T18:00:00-05:00"})
    client.put("/api/profile", json={"dado_voice": "calm", "quiet_start": "22:00", "quiet_end": "07:30"})

    home = client.get("/api/home", params={"timezone": TZ}).json()
    assert home["mood"] == "ready" and home["line"] == "Almost time!"
    assert home["next_event"]["label"] == "Lunch with Ana at 12:10"
    assert home["todo"] == {"done": 0, "total": 1, "left": 1}
    assert home["voice"] == "calm" and home["google_connected"] is True


def test_chat_returns_change_cards_and_mood(client, connect, monkeypatch):
    import llm
    import routes.chat as chat

    connect("sam@example.com", {"sam@example.com": {"accessRole": "owner", "primary": True}})
    seen_tools = []

    def fake_agent(instruction, message, tools):
        seen_tools.extend(tool.__name__ for tool in tools)
        create = next(tool for tool in tools if tool.__name__ == "create_event")
        create(title="Coffee with Ana", start_time="2026-12-21T14:00:00-05:00", end_time="2026-12-21T15:00:00-05:00")
        return "Done! Coffee with Ana is on Monday at 2."

    monkeypatch.setattr(chat, "run_agent", fake_agent)
    monkeypatch.setattr(llm, "complete", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    reply = client.post("/api/chat", json={"message": "coffee with Ana monday 2pm", "timezone": TZ}).json()
    assert reply["mood"] == "happy"
    card = reply["cards"][0]
    assert (card["kind"], card["title"], card["start"]) == ("event", "Coffee with Ana", "2026-12-21T14:00:00-05:00")
    assert card["action_id"] in reply["action_ids"]
    assert "add_task" in seen_tools and len(seen_tools) > 1


def test_chat_without_google_still_works(client, monkeypatch):
    import llm
    import routes.chat as chat

    seen = {}

    def fake_agent(instruction, message, tools):
        seen["tools"] = [tool.__name__ for tool in tools]
        seen["instruction"] = instruction
        return "Those two overlap, want me to move one?"

    monkeypatch.setattr(chat, "run_agent", fake_agent)
    monkeypatch.setattr(llm, "complete", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    response = client.post("/api/chat", json={"message": "hi", "timezone": TZ})
    assert response.status_code == 200, response.text
    assert "create_event" in seen["tools"] and "not connected" in seen["instruction"]
    assert response.json()["mood"] == "clash"
