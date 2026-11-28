"""FastAPI app: serves the browser demo, mints LiveKit tokens, text chat, trace API."""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import trace
from app.config import settings

STATIC_DIR = Path(__file__).resolve().parent / "static"
app = FastAPI(title="Soki Voice", version="0.2.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Text conversations kept in memory for the demo page (lost on restart; fine for dev).
_text_sessions: dict[str, object] = {}


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, object]:
    return {"status": "ok", "missing_keys": settings.missing_voice_keys(), "config": settings.snapshot()}


@app.post("/api/token")
async def token() -> dict[str, str]:
    """Create a fresh room per call and dispatch the agent into it."""
    if not (settings.livekit_url and settings.livekit_api_key and settings.livekit_api_secret):
        raise HTTPException(503, "LiveKit keys are not set in .env")
    from livekit import api  # imported here so the app runs without LiveKit keys

    room = f"call-{uuid.uuid4().hex[:10]}"
    jwt = (
        api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(f"caller-{uuid.uuid4().hex[:8]}")  # opaque id, no personal data
        .with_grants(api.VideoGrants(room_join=True, room=room))
        .with_room_config(api.RoomConfiguration(agents=[api.RoomAgentDispatch(agent_name=settings.agent_name)]))
        .to_jwt()
    )
    return {"url": settings.livekit_url, "token": jwt, "room": room}


class ChatIn(BaseModel):
    text: str
    session_id: str | None = None


@app.post("/api/chat")
async def chat(payload: ChatIn) -> dict[str, object]:
    """Text mode: same prompt and tools as voice, no audio."""
    if not settings.anthropic_api_key:
        raise HTTPException(503, "ANTHROPIC_API_KEY is not set in .env")
    from app.brain import TextConversation

    convo = _text_sessions.get(payload.session_id or "")
    if convo is None:
        convo = TextConversation()
        _text_sessions[convo.call_id] = convo
    result = convo.send(payload.text)  # type: ignore[attr-defined]
    return {"session_id": convo.call_id, "reply": result.reply,  # type: ignore[attr-defined]
            "tools": [t["name"] for t in result.tools_called], "llm_ms": round(result.llm_ms)}


@app.get("/api/calls")
async def calls() -> list[dict[str, object]]:
    return trace.list_calls()


@app.get("/api/calls/{call_id}")
async def call_detail(call_id: str) -> dict[str, object]:
    data = trace.get_call(call_id)
    if not data["call"]:
        raise HTTPException(404, "call not found")
    return data
