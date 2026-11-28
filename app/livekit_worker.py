"""LiveKit voice worker: STT -> LLM (+ tools) -> TTS, with per-turn tracing.

Run: python -m app.livekit_worker download-files   (once, fetches the Silero VAD model)
     python -m app.livekit_worker dev

Written against livekit-agents 1.8.x docs (Nov 2026). Latency numbers come from
LiveKit's per-message metrics on `conversation_item_added`; we only convert
seconds to milliseconds and store them.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from dotenv import load_dotenv
from livekit import agents
from livekit.agents import Agent, AgentServer, AgentSession, RunContext, function_tool
from livekit.plugins import anthropic, cartesia, deepgram, silero

from app import tools, trace
from app.config import settings
from app.prompts import GREETING_INSTRUCTIONS, build_system_prompt

load_dotenv()
log = logging.getLogger("soki")
server = AgentServer()


def _metric(metrics: Any, key: str) -> float | None:
    """ChatMessage.metrics may be a dict or an object depending on version."""
    if metrics is None:
        return None
    value = metrics.get(key) if isinstance(metrics, dict) else getattr(metrics, key, None)
    return float(value) if value is not None else None


def _ms(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds * 1000, 1)


class CallState:
    """Per-call bookkeeping shared by the agent's tools and the session events."""

    def __init__(self, call_id: str):
        self.call_id = call_id
        # A turn = one user message plus every agent message until the next user message.
        # Turn 0 is the greeting (no user side). Tool turns produce 2+ agent messages.
        self.turn_index = 0
        self.turn_row_id: int | None = None
        self.pending_user: dict[str, Any] | None = None


class SokiSupportAgent(Agent):
    def __init__(self, state: CallState) -> None:
        super().__init__(instructions=build_system_prompt())
        self.state = state
        self.support = tools.SupportSession()  # verified orders for this call

    def _run(self, name: str, **args: Any) -> dict[str, Any]:
        timer = trace.ToolTimer(self.state.call_id, self.state.turn_index, name, args)
        with timer:
            timer.result = self.support.run(name, args)
        return timer.result

    # Each action is its own tool so the simulator can check the right one was used.
    @function_tool
    async def lookup_order(self, context: RunContext, order_id: str) -> dict:
        """Look up an order's status, items, ship and delivery dates.

        Args:
            order_id: The order number exactly as the caller said it, in words or digits.
                Do not convert words to digits yourself.
        """
        return self._run("lookup_order", order_id=order_id)

    @function_tool
    async def verify_caller(self, context: RunContext, order_id: str, name: str = "", phone_last4: str = "") -> dict:
        """Confirm the caller owns an order before sharing or changing anything about it.
        Verify each order separately.

        Args:
            order_id: The order number exactly as the caller said it.
            name: The caller's name, if they gave it.
            phone_last4: Last four phone digits as the caller said them, if given.
        """
        return self._run("verify_caller", order_id=order_id, name=name, phone_last4=phone_last4)

    @function_tool
    async def find_orders_by_phone(self, context: RunContext, phone_last4: str, name: str) -> dict:
        """Find orders when the caller doesn't know the order number.

        Args:
            phone_last4: Last four digits of the caller's phone number, as they said it.
            name: The caller's name.
        """
        return self._run("find_orders_by_phone", phone_last4=phone_last4, name=name)

    @function_tool
    async def check_return_eligibility(self, context: RunContext, order_id: str) -> dict:
        """Check if an order can be returned. Call before promising any return or refund."""
        return self._run("check_return_eligibility", order_id=order_id)

    @function_tool
    async def initiate_return(self, context: RunContext, order_id: str, reason: str) -> dict:
        """Start a return, only after the caller confirms they want it."""
        return self._run("initiate_return", order_id=order_id, reason=reason)

    @function_tool
    async def cancel_order(self, context: RunContext, order_id: str) -> dict:
        """Cancel an order that has not shipped, only after the caller confirms."""
        return self._run("cancel_order", order_id=order_id)

    @function_tool
    async def product_info(self, context: RunContext, query: str) -> dict:
        """Search rugs by material, name or price, for example 'wool under 2000'."""
        return self._run("product_info", query=query)

    @function_tool
    async def get_policy(self, context: RunContext) -> dict:
        """Get the full return, refund, shipping and cancellation policy."""
        return self._run("get_policy")

    @function_tool
    async def escalate_to_human(self, context: RunContext, reason: str, order_id: str | None = None) -> dict:
        """Transfer to a human for fraud, stolen or missing packages, double charges, a request for a human, or disputes outside policy."""
        return self._run("escalate_to_human", reason=reason, order_id=order_id)


def build_tts():
    if settings.tts_provider == "deepgram":
        return deepgram.TTS(model=settings.deepgram_tts_model, api_key=settings.deepgram_api_key)
    return cartesia.TTS(model=settings.tts_model, voice=settings.tts_voice, api_key=settings.cartesia_api_key)


def prewarm(proc: agents.JobProcess) -> None:
    # Load VAD once per worker process, not once per call.
    proc.userdata["vad"] = silero.VAD.load()


server.setup_fnc = prewarm


@server.rtc_session(agent_name=settings.agent_name)
async def soki_support(ctx: agents.JobContext) -> None:
    call_id = ctx.room.name
    state = CallState(call_id)
    trace.start_call(call_id, "livekit", settings.snapshot())

    session = AgentSession(
        stt=deepgram.STT(model=settings.stt_model, language=settings.stt_language, api_key=settings.deepgram_api_key),
        llm=anthropic.LLM(model=settings.llm_model, api_key=settings.anthropic_api_key),
        tts=build_tts(),
        vad=ctx.proc.userdata.get("vad") or silero.VAD.load(),
        allow_interruptions=settings.allow_interruptions,
        # Phase 4 adds the semantic turn detector here behind TURN_DETECTION=semantic.
    )

    @session.on("conversation_item_added")
    def _on_item(ev: Any) -> None:
        item = ev.item
        role = getattr(item, "role", None)
        text = getattr(item, "text_content", None) or ""
        m = getattr(item, "metrics", None)
        if role == "user":
            # A new user message starts a new turn.
            if state.turn_row_id is not None:
                state.turn_index += 1
                state.turn_row_id = None
            state.pending_user = {
                "user_text": text,
                "t_user_speech_start": _metric(m, "started_speaking_at"),
                "t_user_speech_end": _metric(m, "stopped_speaking_at"),
                "stt_ms": _ms(_metric(m, "transcription_delay")),
                "end_of_turn_ms": _ms(_metric(m, "end_of_turn_delay")),
                "on_turn_completed_ms": _ms(_metric(m, "on_user_turn_completed_delay")),
            }
        elif role == "assistant":
            if state.turn_row_id is None:
                # First agent message of the turn: its metrics are the "time to first audio".
                user = state.pending_user or {}
                state.turn_row_id = trace.record_turn(
                    call_id, state.turn_index, **user,
                    agent_text=text,
                    interrupted=int(bool(getattr(item, "interrupted", False))),
                    t_agent_speech_start=_metric(m, "started_speaking_at"),
                    llm_ttft_ms=_ms(_metric(m, "llm_node_ttft")),
                    tts_ttfb_ms=_ms(_metric(m, "tts_node_ttfb")),
                    playback_ms=_ms(_metric(m, "playback_latency")),
                    e2e_ms=_ms(_metric(m, "e2e_latency")),
                    tool_ms=trace.tool_time_for_turn(call_id, state.turn_index),
                    is_greeting=state.pending_user is None and state.turn_index == 0,
                )
                state.pending_user = None
            else:
                # Follow-up after a tool call: same turn, keep its LLM time separately.
                trace.append_agent_reply(state.turn_row_id, text, _ms(_metric(m, "llm_node_ttft")),
                                         trace.tool_time_for_turn(call_id, state.turn_index))

    async def _on_shutdown() -> None:
        # Rule 7: log token / character / audio usage for every call.
        usage = getattr(session, "usage", None)
        for u in getattr(usage, "model_usage", None) or []:
            detail = u.model_dump() if hasattr(u, "model_dump") else getattr(u, "__dict__", {"repr": repr(u)})
            trace.record_usage(call_id, getattr(u, "provider", None), getattr(u, "model", None), detail)
        trace.end_call(call_id)

    ctx.add_shutdown_callback(_on_shutdown)

    await session.start(room=ctx.room, agent=SokiSupportAgent(state))
    await session.generate_reply(instructions=GREETING_INSTRUCTIONS)

    # Hard cap on call length so a public demo cannot run up the bill.
    async def _call_timer() -> None:
        await asyncio.sleep(settings.max_call_seconds)
        await session.say("We've reached the time limit for this demo call. Thanks for calling Soki Rugs.")
        ctx.shutdown(reason="max_call_seconds")

    asyncio.create_task(_call_timer())


if __name__ == "__main__":
    missing = settings.missing_voice_keys()
    if missing:
        raise SystemExit(f"Missing in .env: {', '.join(missing)}")
    agents.cli.run_app(server)
