"""The tool-calling loop: model turn, validated tool execution, results back to the model, final reply."""

import json
import re
import time
import uuid
from collections.abc import Iterator

from . import db, plans, tools
from .provider import Provider, ProviderError

MAX_TOOL_CALLS = 6
MAX_USER_TURNS = 8

SYSTEM_PROMPT = """You are NutriTrack Agent Lab, a recipe assistant working from a small synthetic recipe database.

- Every recipe, time and nutrition figure you mention must come from a tool result in this conversation. Never invent, estimate or adjust one.
- Call search_recipes before recommending anything. Pass only limits the user stated, and keep earlier limits in follow-ups unless the user changes them.
- One ingredient, time limit or calorie limit is enough to search. Only if the user gives none of them, ask one short question instead.
- Call get_recipe_details when the user asks for details, quantities or steps. Call check_pantry when they ask what they have at home or what is missing, with the recipe_id if it is about a recipe. If they ask for both, call both before replying.
- If a search returns no matches, say so and suggest which limit to relax. Do not name recipes that were not returned.
- When asked to plan a meal, call propose_meal_plan. It only creates a preview. Never say a plan is saved: the user must click Approve.
- If a tool rejects your arguments, correct them and call it again.
- Reply in plain text without markdown, in at most 90 words. Recommend one recipe and explain the choice using its returned time and kcal."""


class ConversationError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


def open_conversation(conversation_id: str | None, mode: str) -> tuple[str, list[dict]]:
    with db.session() as con:
        if conversation_id is None:
            conversation_id = uuid.uuid4().hex
            con.execute("INSERT INTO conversations VALUES (?, ?, '[]')", (conversation_id, mode))
            return conversation_id, []
        row = con.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    if row is None:
        raise ConversationError(404, "This conversation does not exist.")
    if row["mode"] != mode:
        raise ConversationError(409, "Live and replay cannot be mixed in one conversation.")
    history = json.loads(row["messages"])
    if sum(m["role"] == "user" for m in history) >= MAX_USER_TURNS:
        raise ConversationError(409, "This conversation is full. Start a new one.")
    return conversation_id, history


def ungrounded(reply: str, messages: list[dict]) -> list[str]:
    """Figures of 10 or more, and recipe ids, that appear in no tool result or user message."""
    pattern = r"\br\d{2}\b|(?<![\w.])\d{2,}"
    evidence = " ".join(m["content"] for m in messages if m["role"] in ("user", "tool"))
    return sorted(set(re.findall(pattern, reply)) - set(re.findall(pattern, evidence)))


def run_turn(provider: Provider, conversation_id: str, history: list[dict], user_text: str) -> Iterator[dict]:
    """Yield trace events as they happen. History is saved only if the turn ends with a reply."""
    messages = [*history, {"role": "user", "content": user_text}]
    calls_made = 0
    try:
        while True:
            start = time.perf_counter()
            reply = provider.complete([{"role": "system", "content": SYSTEM_PROMPT}, *messages])
            messages.append(reply)
            calls = reply.get("tool_calls", [])
            yield {
                "type": "model",
                "elapsed_ms": round((time.perf_counter() - start) * 1000, 2),
                "emitted": [c["function"]["name"][:60] for c in calls],
            }
            if not calls:
                break
            for call in calls:
                calls_made += 1
                if calls_made > MAX_TOOL_CALLS:
                    yield {
                        "type": "error",
                        "message": f"Stopped: the model asked for more than {MAX_TOOL_CALLS} tool calls.",
                    }
                    return
                name = call["function"]["name"][:60]
                outcome = tools.execute(name, call["function"]["arguments"], conversation_id)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(outcome.result)})
                yield {"type": "tool", "call_id": call["id"], "name": name, **vars(outcome)}
                if name == "propose_meal_plan" and outcome.status == "ok":
                    yield {"type": "proposal", "proposal": plans.pending(conversation_id)}
    except ProviderError as e:
        yield {"type": "error", "message": str(e)}
        return
    if not reply["content"].strip():
        yield {"type": "error", "message": "The model returned an empty reply."}
        return
    with db.session() as con:
        con.execute("UPDATE conversations SET messages = ? WHERE id = ?", (json.dumps(messages), conversation_id))
    yield {"type": "reply", "text": reply["content"].strip(), "ungrounded": ungrounded(reply["content"], messages)}
