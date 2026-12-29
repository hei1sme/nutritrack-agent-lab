"""Where the next model turn comes from: a live model, or a recording of one.

Both return an assistant message in the Chat Completions wire format, so the agent loop,
tool validation and tool execution are identical in either mode.
"""

import hashlib
import json
import os
from pathlib import Path
from typing import Protocol

import openai
from dotenv import load_dotenv

from .tools import SPECS

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

REPLAYS = Path(__file__).resolve().parent.parent / "replays"


class ProviderError(Exception):
    """Safe to show to the user: never contains keys, headers or raw provider responses."""


class Provider(Protocol):
    def complete(self, messages: list[dict]) -> dict: ...


def live_config() -> dict | None:
    base_url, model = os.environ.get("LLM_BASE_URL"), os.environ.get("LLM_MODEL")
    return {"base_url": base_url, "model": model} if base_url and model else None


class LiveProvider:
    """Native tool calling through the OpenAI Chat Completions API."""

    def __init__(self):
        config = live_config()
        if not config:
            raise ProviderError("Live mode is not configured. Set LLM_BASE_URL and LLM_MODEL in .env, or use replay.")
        self.model = config["model"]
        # The SDK insists on a key; local servers such as LM Studio ignore it.
        self.client = openai.OpenAI(
            base_url=config["base_url"],
            api_key=os.environ.get("LLM_API_KEY") or "not-needed",
            timeout=90,
            max_retries=1,
        )

    def complete(self, messages: list[dict]) -> dict:
        try:
            response = self.client.chat.completions.create(
                model=self.model, messages=messages, tools=SPECS, temperature=0, max_tokens=1024
            )
        except openai.APITimeoutError as e:
            raise ProviderError("The model provider timed out.") from e
        except openai.APIConnectionError as e:
            raise ProviderError("The model provider could not be reached.") from e
        except openai.APIStatusError as e:
            raise ProviderError(f"The model provider returned HTTP {e.status_code}.") from e
        if not response.choices:
            raise ProviderError("The model provider returned no answer.")
        choice = response.choices[0]
        message = {"role": "assistant", "content": choice.message.content or ""}
        if choice.message.tool_calls:
            message["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.function.name, "arguments": call.function.arguments},
                }
                for call in choice.message.tool_calls
                if call.type == "function"
            ]
        elif choice.finish_reason == "length":
            raise ProviderError("The model's reply was cut off before it finished.")
        return message


def digest(turn: list[dict]) -> str:
    """Fingerprint of the tool results the model had seen when it produced a turn."""
    seen = [m["content"] for m in turn if m["role"] == "tool"]
    return hashlib.sha256(json.dumps(seen).encode()).hexdigest()[:16]


def current_turn(messages: list[dict]) -> list[dict]:
    last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
    return messages[last_user:]


def scenarios() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(REPLAYS.glob("*.json"))]


class ReplayProvider:
    """Plays back recorded model turns. Refuses to continue if today's tool results differ from the recording."""

    def complete(self, messages: list[dict]) -> dict:
        prompts = [m["content"] for m in messages if m["role"] == "user"]
        for scenario in scenarios():
            turns = scenario["turns"][: len(prompts)]
            if [t["user"] for t in turns] == prompts:
                break
        else:
            raise ProviderError(
                "Replay only has recorded conversations. Pick one of the replay prompts, or switch to live."
            )
        turn = current_turn(messages)
        step = turns[-1]["steps"][sum(m["role"] == "assistant" for m in turn)]
        if step["after_tool_results"] != digest(turn):
            raise ProviderError(
                "The tool results no longer match this recording. Reseed the database or record it again."
            )
        return step["message"]
