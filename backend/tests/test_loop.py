"""Integration: HTTP API -> agent loop -> real OpenAI SDK adapter -> stub model server, and back."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from app import agent
from app.main import app

FIND = "I have eggs and tomatoes. Find a meal under 500 kcal that takes less than 20 minutes."
client = TestClient(app)


def tool_call(name, arguments, call_id="call_1"):
    raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return {
        "content": None,
        "tool_calls": [{"id": call_id, "type": "function", "function": {"name": name, "arguments": raw}}],
    }


@pytest.fixture
def model(monkeypatch):
    """A Chat Completions server that replies from `replies` (a message, or an HTTP status) and logs requests."""

    class Stub(BaseHTTPRequestHandler):
        replies, requests = [], []

        def do_POST(self):
            self.requests.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
            ok = isinstance(reply, dict)
            finish = "tool_calls" if ok and reply.get("tool_calls") else "stop"
            message = {"role": "assistant", **reply} if ok else None
            body = {"id": "x", "object": "chat.completion", "created": 0, "model": "stub"}
            body["choices"] = [{"index": 0, "finish_reason": finish, "message": message}] if ok else []
            self.send_response(200 if ok else reply)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("LLM_MODEL", "stub")
    yield Stub
    server.shutdown()


def chat(message=FIND, mode="live", conversation_id=None):
    response = client.post("/api/chat", json={"mode": mode, "message": message, "conversation_id": conversation_id})
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines()]


def test_tool_result_goes_back_to_the_model(model):
    search = {"ingredients": ["eggs", "tomatoes"], "under_minutes": 20, "under_kcal": 500}
    model.replies = [tool_call("search_recipes", search), {"content": "Try r01: 12 minutes, 318 kcal."}]
    events = chat()
    assert [e["type"] for e in events] == ["start", "model", "tool", "model", "reply"]
    first, second = model.requests[-2:]
    assert {t["function"]["name"] for t in first["tools"]} == {
        "search_recipes",
        "get_recipe_details",
        "check_pantry",
        "propose_meal_plan",
    }
    returned = second["messages"][-1]
    assert (returned["role"], returned["tool_call_id"]) == ("tool", "call_1")
    assert json.loads(returned["content"]) == events[2]["result"]
    assert events[-1]["ungrounded"] == []


def test_malformed_arguments_are_returned_so_the_model_can_correct_them(model):
    model.replies = [
        tool_call("search_recipes", '{"under_minutes": "soon"}'),
        tool_call("search_recipes", {"under_minutes": 10}, "call_2"),
        {"content": "Done."},
    ]
    assert [e["status"] for e in chat() if e["type"] == "tool"] == ["rejected", "ok"]
    assert "invalid arguments" in model.requests[-2]["messages"][-1]["content"]


def test_tool_calls_are_bounded(model):
    model.replies = [tool_call("search_recipes", {"under_minutes": 10})]
    events = chat()
    assert sum(e["type"] == "tool" for e in events) == agent.MAX_TOOL_CALLS
    assert events[-1]["type"] == "error"


def test_provider_failure_is_visible_and_the_turn_can_be_retried(model):
    model.replies = [500]
    start, error = chat()
    assert error == {"type": "error", "message": "The model provider returned HTTP 500."}
    model.replies = [{"content": "What do you have?"}]
    assert chat(conversation_id=start["conversation_id"])[-1]["type"] == "reply"
    assert [m["role"] for m in model.requests[-1]["messages"]] == ["system", "user"]


def test_figures_missing_from_tool_results_are_flagged(model):
    model.replies = [{"content": "Try r77 with 432 kcal, under 500."}]
    assert chat()[-1]["ungrounded"] == ["432", "r77"]


def test_live_without_configuration_is_refused():
    assert client.post("/api/chat", json={"mode": "live", "message": "hi"}).status_code == 503


def test_replay_runs_tools_and_saves_only_on_approval():
    conversation_id = None
    for scenario in client.get("/api/status").json()["replays"][:1]:
        for prompt in scenario["prompts"]:
            events = chat(prompt, "replay", conversation_id)
            conversation_id = events[0]["conversation_id"]
            assert events[-1]["type"] == "reply"
    proposal = next(e["proposal"] for e in events if e["type"] == "proposal")
    assert client.get("/api/plan").json() == []
    url = f"/api/proposals/{proposal['id']}/approve"
    assert client.post(url).status_code == 200
    assert client.post(url).status_code == 409
    assert len(client.get("/api/plan").json()) == 1


def test_replay_refuses_unrecorded_prompts():
    assert chat("Something new", "replay")[-1]["type"] == "error"


def test_replay_refuses_when_tool_results_changed():
    from app import db

    with db.session() as con:
        con.execute("UPDATE recipes SET kcal = 100 WHERE id = 'r01'")
    assert "no longer match" in chat(FIND, "replay")[-1]["message"]


def test_modes_cannot_be_mixed(model):
    conversation_id = chat(FIND, "replay")[0]["conversation_id"]
    body = {"mode": "live", "message": "hi", "conversation_id": conversation_id}
    assert client.post("/api/chat", json=body).status_code == 409
