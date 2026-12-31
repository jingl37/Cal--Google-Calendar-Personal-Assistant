"""The Muse agent loop, tool schemas and schedule upload prep, with a fake model."""

import json
from types import SimpleNamespace

import pytest

import llm
import schedule_import
from agent_tools import Turn, build_tools


def test_tool_schemas_come_from_signatures_and_docstrings():
    tools = {fn.__name__: llm.function_tool(fn)["function"] for fn in build_tools(Turn(None, "America/Toronto"))}
    params = tools["create_event"]["parameters"]
    assert params["required"] == ["title", "start_time", "end_time"]
    assert params["properties"]["confirmed"]["type"] == "boolean"
    assert "YYYY-MM-DD" in tools["get_schedule"]["parameters"]["properties"]["start_date"]["description"]
    assert tools["add_task"]["parameters"]["properties"]["estimate_minutes"]["type"] == "integer"
    for schema in tools.values():
        json.dumps(schema)  # every tool serialises
        assert all("description" in p for p in schema["parameters"]["properties"].values()), schema["name"]


def _message(content=None, calls=()):
    tool_calls = [SimpleNamespace(id=f"call{i}", function=SimpleNamespace(name=name, arguments=json.dumps(args)))
                  for i, (name, args) in enumerate(calls)]
    return SimpleNamespace(content=content, tool_calls=tool_calls or None)


class FakeCompletions:
    def __init__(self, replies, fail_first=None):
        self.replies, self.requests, self.fail_first = list(replies), [], fail_first

    def create(self, **kwargs):
        self.requests.append(json.loads(json.dumps(kwargs, default=str)))
        if self.fail_first:
            error, self.fail_first = self.fail_first, None
            raise error
        return SimpleNamespace(choices=[SimpleNamespace(message=self.replies.pop(0))])


@pytest.fixture
def fake_model(monkeypatch):
    def install(replies, fail_first=None):
        completions = FakeCompletions(replies, fail_first)
        monkeypatch.setattr(llm, "client", SimpleNamespace(chat=SimpleNamespace(completions=completions)))
        return completions
    return install


def test_agent_runs_tools_and_returns_the_answer(fake_model):
    seen = []

    def lookup(city: str):
        """Weather lookup.

        Args:
            city: City name.
        """
        seen.append(city)
        return {"temp": 3}

    completions = fake_model([_message(calls=[("lookup", {"city": "Toronto"})]), _message("It's 3 degrees.")])
    assert llm.run_agent("system", "weather?", [lookup]) == "It's 3 degrees."
    assert seen == ["Toronto"]
    second = completions.requests[1]["messages"]
    assert second[-1] == {"role": "tool", "tool_call_id": "call0", "content": '{"temp": 3}'}
    assert completions.requests[0]["model"] == llm.MODEL
    assert completions.requests[0]["reasoning_effort"] == llm.REASONING_EFFORT


def test_bad_tool_arguments_go_back_to_the_model(fake_model):
    def ping(x: int):
        """Ping."""
        return "pong"

    completions = fake_model([_message(calls=[("ping", {"wrong": 1})]), _message("Sorry.")])
    assert llm.run_agent("s", "u", [ping]) == "Sorry."
    assert "Bad arguments" in completions.requests[1]["messages"][-1]["content"]


def test_overload_falls_back_to_the_light_model(fake_model, monkeypatch):
    import httpx
    from openai import APIStatusError

    monkeypatch.setattr(llm.time, "sleep", lambda _: None)
    response = httpx.Response(503, request=httpx.Request("POST", "https://api.meta.ai/v1/chat/completions"))
    completions = fake_model([_message("ok")], fail_first=APIStatusError("busy", response=response, body=None))
    assert llm.complete([{"role": "user", "content": "hi"}], attempts=1).content == "ok"
    assert [r["model"] for r in completions.requests] == [llm.MODEL, llm.LIGHT_MODEL]


def test_pdf_pages_become_images():
    import pypdfium2
    pdf = pypdfium2.PdfDocument.new()
    pdf.new_page(200, 100)
    pdf.new_page(200, 100)
    import io
    buffer = io.BytesIO()
    pdf.save(buffer)
    urls = schedule_import.image_urls(buffer.getvalue(), "application/pdf")
    assert len(urls) == 2 and all(u.startswith("data:image/png;base64,") for u in urls)
    with pytest.raises(ValueError):
        schedule_import.image_urls(b"not a pdf", "application/pdf")


def test_chat_turn_creates_event_and_task_with_undo(client, connect, fake_model, db):
    personal = connect("sam@example.com", {"sam@example.com": {"accessRole": "owner", "primary": True}})
    fake_model([
        _message(calls=[
            ("create_event", {"title": "Gym", "start_time": "2026-12-19T07:00:00-05:00",
                              "end_time": "2026-12-19T08:00:00-05:00"}),
            ("add_task", {"title": "Pack gym bag", "due_at": "2026-12-18T22:00:00-05:00"}),
        ]),
        _message("Done: gym tomorrow at 7, and I added a reminder to pack your bag."),
        _message('{"facts": ["Goes to the gym in the morning"]}'),
    ])
    reply = client.post("/api/chat", json={"message": "gym tomorrow 7am, remind me to pack", "timezone": "America/Toronto"})
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["response"].startswith("Done")
    assert [e["summary"] for e in personal.store["sam@example.com"].values()] == ["Gym"]
    assert [t["title"] for t in db.rows("tasks")] == ["Pack gym bag"]
    assert len(body["action_ids"]) == 2
    for action_id in reversed(body["action_ids"]):
        client.post(f"/api/actions/{action_id}/undo")
    assert personal.store["sam@example.com"] == {}
    assert db.rows("tasks") == []
