"""FastAPI app: serves the browser demo, mints LiveKit tokens, text chat, trace API."""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import auth, trace
from app.config import settings

STATIC_DIR = Path(__file__).resolve().parent / "static"
app = FastAPI(title="Soki Voice", version="0.2.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

@app.middleware("http")
async def passcode_gate(request: Request, call_next):
    """Block every route except the login page until the passcode cookie is set."""
    path = request.url.path
    if not auth.enabled() or path in auth.PUBLIC_PATHS or auth.cookie_valid(request.cookies.get(auth.COOKIE_NAME)):
        return await call_next(request)
    # A browser opening a page asks for HTML: send it to the login page.
    # fetch() calls from our JS and API clients get a 401 JSON instead.
    # Decided by the Accept header, not the path, because on Vercel every request
    # is routed through /api/index and the path can't be trusted for this.
    wants_html = request.method == "GET" and "text/html" in request.headers.get("accept", "")
    if wants_html:
        return RedirectResponse("/login", status_code=303)
    return JSONResponse({"detail": "Passcode required"}, status_code=401)


class LoginIn(BaseModel):
    passcode: str


@app.get("/login")
async def login_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "login.html")


@app.post("/api/login")
async def login(payload: LoginIn, request: Request) -> JSONResponse:
    # Vercel puts the real client IP first in x-forwarded-for.
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0].strip()
    if auth.locked_out(ip):
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
    if not auth.check_passcode(ip, payload.passcode):
        raise HTTPException(401, "Wrong passcode")
    resp = JSONResponse({"ok": True})
    resp.set_cookie(auth.COOKIE_NAME, auth.make_cookie(), max_age=auth.COOKIE_MAX_AGE,
                    httponly=True, secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
                    samesite="lax")
    return resp


@app.post("/api/logout")
async def logout() -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE_NAME)
    return resp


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


@app.get("/api/demo-data")
async def demo_data() -> dict[str, object]:
    """Mock orders and products for testers, with what each order is good for testing.
    Behind the passcode like everything else. All of this is fake demo data."""
    from app import tools

    scenarios = []
    for oid, o in tools._STORE["orders"].items():
        ret = tools.check_return_eligibility(oid)
        if o["status"] == "processing":
            tests, say = "Not shipped yet, can be cancelled", f"Please cancel order {oid}."
        elif o["status"] == "delayed":
            tests, say = "Delayed delivery, frustrated caller", f"Where is my order {oid}? It's late."
        elif o["status"] == "in_transit":
            tests, say = "Order status and delivery date", f"Where is my order {oid}?"
        elif ret.get("eligible"):
            tests, say = f"Return allowed until {ret['return_by']}", f"I want to return order {oid}."
        else:
            tests, say = ret.get("reason", "Return not allowed"), f"Can I get a refund for order {oid}?"
        scenarios.append({"order_id": oid, "customer": o["customer"], "phone_last4": o["phone_last4"],
                          "status": o["status"].replace("_", " "), "items": [i["name"] for i in o["items"]],
                          "total": o["total"], "tests": tests, "try_saying": say})
    products = [{"name": p["name"], "category": p["category"], "price_from": p["price_from"],
                 "in_stock": p["in_stock"], "sizes": p["sizes"]} for p in tools._STORE["products"]]
    extra = [
        {"tests": "Forgot order number", "try_saying": "I forgot my order number. I'm Priya Sharma, phone ends 3321."},
        {"tests": "Wrong person (should be refused)", "try_saying": "I'm Rahul Verma, check order 48213."},
        {"tests": "Escalation", "try_saying": "I was charged twice for my order."},
        {"tests": "Product question", "try_saying": "Do you have wool rugs under two thousand dollars?"},
    ]
    return {"orders": scenarios, "products": products, "other_scenarios": extra}


@app.get("/api/calls")
async def calls() -> list[dict[str, object]]:
    return trace.list_calls()


@app.get("/api/calls/{call_id}")
async def call_detail(call_id: str) -> dict[str, object]:
    data = trace.get_call(call_id)
    if not data["call"]:
        raise HTTPException(404, "call not found")
    return data
