"""HTTP API. Also serves the built frontend when frontend/dist exists."""

import json
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints

from . import agent, db, plans
from .provider import LiveProvider, ProviderError, ReplayProvider, live_config, scenarios


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    yield


app = FastAPI(title="NutriTrack Agent Lab", lifespan=lifespan)


class ChatRequest(BaseModel):
    mode: Literal["live", "replay"]
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    conversation_id: str | None = None


@app.get("/api/status")
def status() -> dict:
    config = live_config()
    return {
        "live_model": config and config["model"],
        "max_tool_calls": agent.MAX_TOOL_CALLS,
        "replays": [
            {"id": s["id"], "title": s["title"], "recorded": s["recorded"], "prompts": [t["user"] for t in s["turns"]]}
            for s in scenarios()
        ],
    }


@app.post("/api/chat")
def chat(request: ChatRequest) -> StreamingResponse:
    """Stream one turn as newline-delimited JSON events."""
    try:
        provider = LiveProvider() if request.mode == "live" else ReplayProvider()
        conversation_id, history = agent.open_conversation(request.conversation_id, request.mode)
    except ProviderError as e:
        raise HTTPException(503, str(e)) from e
    except agent.ConversationError as e:
        raise HTTPException(e.status_code, str(e)) from e

    def lines():
        yield json.dumps({"type": "start", "conversation_id": conversation_id, "mode": request.mode}) + "\n"
        for event in agent.run_turn(provider, conversation_id, history, request.message):
            yield json.dumps(event) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


@app.get("/api/plan")
def plan() -> list[dict]:
    return plans.saved()


@app.post("/api/proposals/{proposal_id}/approve")
def approve(proposal_id: str) -> list[dict]:
    try:
        return plans.approve(proposal_id)
    except plans.ApprovalError as e:
        raise HTTPException(e.status_code, str(e)) from e


dist = db.BACKEND.parent / "frontend" / "dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True))
