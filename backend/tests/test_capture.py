"""Plans from messages, and exams and due dates from a syllabus."""

import io
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

import capture
import schedule_import

SECRET = "Maya: my locker code is 4471. dinner fri at 7 at Luigi's?"
DAY = (date.today() + timedelta(days=9)).isoformat()


@pytest.fixture
def model(monkeypatch):
    """The model's next answer, and what it was sent."""
    box = SimpleNamespace(answer={}, sent=[], models=[])

    def complete(messages, models=None, **_):
        box.sent.append(messages[0]["content"])
        box.models.append(models)
        return SimpleNamespace(content=box.answer if isinstance(box.answer, str) else json.dumps(box.answer))
    monkeypatch.setattr(capture, "complete", complete)
    monkeypatch.setattr(schedule_import, "complete", complete)
    return box


def share(client, **form):
    files = {"file": form.pop("file")} if "file" in form else None
    return client.post("/api/extract", data={"timezone": "UTC", **form}, files=files)


def test_a_message_becomes_cards_and_is_forgotten(client, db, model):
    client.post("/api/events", json={"title": "Choir", "start": f"{DAY}T19:30:00+00:00", "end": f"{DAY}T20:30:00+00:00", "timezone": "UTC"})
    model.answer = {"plans": [
        {"kind": "event", "title": "Dinner with Maya", "date": DAY, "start_time": "19:00", "end_time": None, "location": "Luigi's"},
        {"kind": "todo", "title": "Bring cake", "date": DAY, "start_time": None},
        {"kind": "event", "title": "Beach day", "date": DAY},
        {"kind": "event", "title": "Catch up", "date": None},
        {"kind": "event", "title": ""}]}
    reply = share(client, text=SECRET).json()
    dinner, cake, beach, someday = reply["items"]
    assert "7:00 PM to 8:00 PM at Luigi's." in dinner["body"] and "Overlaps with Choir" in dinner["body"]
    assert cake["kind"] == "proposed_task" and someday["kind"] == "proposed_task" and "No date" in someday["body"]
    assert beach["payload"]["all_day"] and SECRET in model.sent[0]
    assert "4471" not in json.dumps(db.tables, default=str)  # nothing of the message is kept
    assert len(db.rows("events")) == 1  # only a yes adds it
    assert share(client, text=SECRET).json()["items"] == []  # sharing it twice doesn't double the cards
    for card in reply["items"]:
        assert client.post(f"/api/inbox/{card['id']}/accept").status_code == 200, card
    assert {e["title"] for e in db.rows("events")} == {"Choir", "Dinner with Maya", "Beach day"}
    assert {t["title"]: t["origin"] for t in db.rows("tasks")} == {"Bring cake": "message", "Catch up": "message"}


def test_late_nights_and_screenshots(client, model):
    model.answer = {"plans": [{"kind": "event", "title": "Party", "date": DAY, "start_time": "22:00", "end_time": "01:00"}]}
    [card] = share(client, file=("chat.png", b"png", "image/png")).json()["items"]
    length = datetime.fromisoformat(card["payload"]["end"]) - datetime.fromisoformat(card["payload"]["start"])
    assert length == timedelta(hours=3) and model.sent[0][0]["type"] == "image_url" and len(model.models[0]) == 1


def test_unreadable_answers_and_bad_input(client, model, db):
    assert share(client, text="  ").status_code == 422
    assert share(client, text="x" * 20_000).status_code == 413
    assert share(client, file=("a.heic", b"x", "image/heic")).status_code == 415
    model.answer = "Sure! Here you go"
    assert share(client, text="hi").status_code == 422
    model.answer = {"plans": []}
    assert share(client, text="hi").json() == {"items": [], "found": 0}
    assert db.rows("inbox_items") == []


def test_syllabus_exams_and_due_dates(client, db, model):
    past = (date.today() - timedelta(days=3)).isoformat()
    model.answer = {"classes": [], "exams": [
        {"title": "CS 101 Midterm", "date": DAY, "start_time": "14:00", "end_time": "16:00", "location": "Gym"},
        {"title": "CS 101 Final", "date": DAY}, {"title": "Old quiz", "date": past}],
        "deadlines": [{"title": "CS 101 Essay", "date": DAY}, {"title": "No date", "date": "week 3"}]}
    up = client.post("/api/schedule/upload", files={"file": ("s.png", b"png", "image/png")}, data={"timezone": "UTC"})
    assert up.status_code == 200, up.text
    body = up.json()
    assert (len(body["exams"]), len(body["deadlines"]), body["past"]) == (2, 1, 1)
    where = f"/api/schedule/{body['conversation_id']}"
    bad = [{**body["exams"][0], "end_time": "13:00"}]
    assert client.put(where, json={"classes": [], "exams": bad}).status_code == 422
    assert client.put(where, json={"classes": [], "exams": body["exams"], "deadlines": body["deadlines"]}).status_code == 200
    done = client.post(f"{where}/import", params={"timezone": "UTC"}).json()
    assert done["message"] == "Added 2 exams, 1 due date to Lately."
    events = {e["title"]: e for e in db.rows("events")}
    assert events["CS 101 Final"]["all_day"] and events["CS 101 Midterm"]["starts_at"] == f"{DAY}T14:00:00+00:00"
    [task] = db.rows("tasks")
    assert task["due_at"] == f"{DAY}T23:59:00+00:00" and task["origin"] == "syllabus"
    for action in reversed(done["action_ids"]):
        assert client.post(f"/api/actions/{action}/undo").status_code == 200
    assert db.rows("events") == [] and db.rows("tasks") == []


def test_nothing_left_to_add(client, model):
    model.answer = {"classes": [], "exams": [{"title": "Quiz", "date": "2020-01-01"}], "deadlines": []}
    reply = client.post("/api/schedule/upload", files={"file": ("s.png", b"png", "image/png")}, data={"timezone": "UTC"})
    assert reply.status_code == 422 and "already passed" in reply.json()["detail"]


def test_later_pdf_pages_are_read_as_text(model):
    import pypdfium2
    pdf = pypdfium2.PdfDocument.new()
    for _ in range(8):
        pdf.new_page(200, 200)
    out = io.BytesIO()
    pdf.save(out)
    assert schedule_import.later_pages(out.getvalue(), "application/pdf").strip() == ""
    assert schedule_import.later_pages(b"x", "image/png") == ""


def chat_with(monkeypatch, script):
    """Nico's next turns, each a function that gets the tools."""
    import routes.chat as chat
    said, facts = [], []

    def agent(instruction, message, tools, images=None):
        said.append(instruction)
        return script.pop(0)({tool.__name__: tool for tool in tools})
    monkeypatch.setattr(chat, "run_agent", agent)
    monkeypatch.setattr(chat.llm, "complete", lambda messages, **k: facts.append(messages) or SimpleNamespace(content='{"facts":[]}'))
    return said, facts


def test_a_message_pasted_in_the_chat(client, db, monkeypatch):
    def finds(do):
        do["forget_message"]()
        found = do["propose_plan"]("Dinner with Maya", date=DAY, start_time="19:00", location="Luigi's")
        do["propose_plan"]("Dinner with Maya", date=DAY, start_time="19:00", location="Luigi's")  # twice is still one card
        do["propose_plan"]("Bring cake", kind="todo", date=DAY)
        assert "error" in do["answer_plan"](found["id"], True)  # only the person can say yes
        return "Found two plans."

    def says_yes(do):
        assert do["answer_plan"]("p1", True) == {"added": "Dinner with Maya"} and "error" in do["answer_plan"]("p1", True)
        do["answer_plan"]("p2", False)
        return "Added dinner."
    said, facts = chat_with(monkeypatch, [finds, says_yes])
    first = client.post("/api/chat", json={"message": SECRET, "timezone": "UTC"}).json()
    assert [p["title"] for p in first["plans"]] == ["Dinner with Maya", "Bring cake"] and first["cards"] == []
    assert db.rows("events") == [] and SECRET in said[0]
    assert "4471" not in json.dumps(db.tables, default=str) and facts == []
    assert db.rows("conversations")[0]["title"] == "Plans from a message"

    second = client.post("/api/chat", json={"message": "yes to dinner, no cake", "timezone": "UTC", "conversation_id": first["conversation_id"]}).json()
    assert "4471" not in said[1] and '"p1"' in said[1]
    assert [c["title"] for c in second["cards"]] == ["Dinner with Maya"] and second["plans"] == [] and sorted(second["answered"].values()) == [False, True]
    assert client.get("/api/inbox").json()["items"] == [] and db.rows("tasks") == [] and len(facts) == 1
    for action in reversed(second["action_ids"]):
        assert client.post(f"/api/actions/{action}/undo").status_code == 200
    assert db.rows("events") == []


def test_a_paste_is_not_kept_even_if_nico_forgets_to_say_so(client, db, monkeypatch):
    chat_with(monkeypatch, [lambda do: "No plans in that one.", lambda do: do["forget_message"]() and "Nothing here."])
    client.post("/api/chat", json={"message": SECRET, "timezone": "UTC", "pasted": True})
    client.post("/api/chat/attachment", files={"file": ("Maya 4471.png", b"png", "image/png")}, data={"timezone": "UTC"})
    kept = json.dumps(db.tables, default=str)
    assert "4471" not in kept and "data:image" not in kept


def test_a_failed_turn_keeps_nothing(client, db, monkeypatch):
    chat_with(monkeypatch, [lambda do: 1 / 0])
    assert client.post("/api/chat", json={"message": SECRET, "timezone": "UTC"}).status_code == 500
    assert "locker" not in json.dumps(db.tables, default=str)


def test_a_long_syllabus_dropped_in_the_chat(client, db, monkeypatch):
    import routes.chat as chat
    monkeypatch.setattr(chat, "image_urls", lambda *a: ["data:image/png;base64,AA=="])
    monkeypatch.setattr(chat, "later_pages", lambda *a: "Final exam is on page 9")

    def adds(do):
        do["create_event"]("CS 101", f"{DAY}T09:00:00", f"{DAY}T10:00:00", repeat="RRULE:FREQ=WEEKLY;COUNT=12")
        do["create_event"]("CS 101 Final", f"{DAY}T14:00:00", f"{DAY}T16:00:00")
        do["add_task"]("CS 101 Essay", due_at=f"{DAY}T23:59:00")
        return "All added."
    said, _ = chat_with(monkeypatch, [lambda do: "I found CS 101, a final and an essay. Add them?", adds])
    first = client.post("/api/chat/attachment", files={"file": ("cs101.pdf", b"%PDF", "application/pdf")}, data={"timezone": "UTC"}).json()
    assert "Final exam is on page 9" in said[0] and db.rows("events") == []
    second = client.post("/api/chat", json={"message": "yes", "timezone": "UTC", "conversation_id": first["conversation_id"]}).json()
    assert "a final and an essay" in said[1] and len(second["cards"]) == 3
    assert {e["title"] for e in db.rows("events")} == {"CS 101", "CS 101 Final"} and db.rows("tasks")[0]["title"] == "CS 101 Essay"
