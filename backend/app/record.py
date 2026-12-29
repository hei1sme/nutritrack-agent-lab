"""Record the replay scenarios from the live model: `python -m app.record`.

Runs against a fresh temporary database, so recordings never depend on local state.
"""

import json
import os
import tempfile
from datetime import date

from . import agent, db
from .provider import REPLAYS, LiveProvider, current_turn, digest

SCENARIOS = [
    (
        "1-find-and-plan",
        "Find a meal, then plan it",
        [
            "I have eggs and tomatoes. Find a meal under 500 kcal that takes less than 20 minutes.",
            "Make it under 200 kcal instead.",
            "Plan that for dinner today, 2 servings.",
        ],
    ),
    (
        "2-pantry-check",
        "Read a recipe and check the pantry",
        [
            "What can I cook with tofu and spinach in less than 15 minutes?",
            "How do I cook it, and which of its ingredients do I have at home?",
        ],
    ),
    ("3-no-match", "Nothing matches", ["I only have chicken. Find something that takes less than 10 minutes."]),
    ("4-clarify", "Too vague to search", ["I'm hungry. What should I eat?"]),
]


class Recorder:
    def __init__(self):
        self.live, self.steps = LiveProvider(), []

    def complete(self, messages):
        message = self.live.complete(messages)
        self.steps.append({"after_tool_results": digest(current_turn(messages)), "message": message})
        return message


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        os.environ["NUTRITRACK_DB"] = f"{folder}/record.db"
        db.init()
        for name, title, prompts in SCENARIOS:
            conversation_id, turns = None, []
            for prompt in prompts:
                recorder = Recorder()
                conversation_id, history = agent.open_conversation(conversation_id, "live")
                for event in agent.run_turn(recorder, conversation_id, history, prompt):
                    if event["type"] == "error":
                        raise SystemExit(f"{name}: {event['message']}")
                    print(name, json.dumps(event)[:400])
                turns.append({"user": prompt, "steps": recorder.steps})
            recorded = {"model": recorder.live.model, "date": date.today().isoformat()}
            body = {"id": name, "title": title, "recorded": recorded, "turns": turns}
            (REPLAYS / f"{name}.json").write_text(
                json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )


if __name__ == "__main__":
    main()
