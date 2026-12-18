"""Text-mode support brain: Claude + tools, no audio.

The voice worker uses the same prompt and tool functions through LiveKit. This
class exists so the simulator and scripted tests can run conversations cheaply
in text, which is what the plan's "keep the brain independent of audio" means.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from anthropic import Anthropic

from app import trace
from app.config import settings
from app.prompts import build_system_prompt
from app.tools import TOOL_SCHEMAS, SupportSession

MAX_TOOL_ROUNDS = 5  # stop runaway tool loops


@dataclass
class TurnResult:
    reply: str
    tools_called: list[dict[str, Any]]
    llm_ms: float
    input_tokens: int
    output_tokens: int


@dataclass
class TextConversation:
    call_id: str = field(default_factory=lambda: f"text-{uuid.uuid4().hex[:10]}")
    source: str = "text"
    messages: list[dict[str, Any]] = field(default_factory=list)
    turn_index: int = 0
    persist: bool = True

    def __post_init__(self) -> None:
        self.client = Anthropic(api_key=settings.anthropic_api_key or None)
        self.support = SupportSession()
        self.system_prompt = build_system_prompt()
        if self.persist:
            trace.start_call(self.call_id, self.source, settings.snapshot())

    def send(self, user_text: str) -> TurnResult:
        self.messages.append({"role": "user", "content": user_text})
        tools_called: list[dict[str, Any]] = []
        in_tok = out_tok = 0
        t0 = time.perf_counter()

        for _ in range(MAX_TOOL_ROUNDS):
            resp = self.client.messages.create(
                model=settings.llm_model, max_tokens=settings.llm_max_tokens,
                system=self.system_prompt, tools=TOOL_SCHEMAS, messages=self.messages,
            )
            in_tok += resp.usage.input_tokens
            out_tok += resp.usage.output_tokens
            self.messages.append({"role": "assistant", "content": [b.model_dump() for b in resp.content]})

            tool_uses = [b for b in resp.content if b.type == "tool_use"]
            if not tool_uses:
                break
            results = []
            for tu in tool_uses:
                t_start = time.time()
                result = self.support.run(tu.name, dict(tu.input))
                if self.persist:
                    trace.record_tool_call(self.call_id, self.turn_index, tu.name, dict(tu.input), result, t_start, time.time())
                tools_called.append({"name": tu.name, "args": dict(tu.input), "result": result})
                results.append({"type": "tool_result", "tool_use_id": tu.id, "content": json.dumps(result, default=str)})
            self.messages.append({"role": "user", "content": results})

        # Collapse newlines: replies are spoken, and TTS treats them as odd pauses.
        reply = " ".join(" ".join(b.text for b in resp.content if b.type == "text").split())
        llm_ms = (time.perf_counter() - t0) * 1000
        if self.persist:
            trace.record_turn(self.call_id, self.turn_index, user_text=user_text, agent_text=reply,
                              tool_ms=trace.tool_time_for_turn(self.call_id, self.turn_index),
                              text_turn_total_ms=llm_ms, tools=[t["name"] for t in tools_called])
            trace.record_usage(self.call_id, "anthropic", settings.llm_model,
                               {"input_tokens": in_tok, "output_tokens": out_tok, "turn_index": self.turn_index})
        self.turn_index += 1
        return TurnResult(reply, tools_called, llm_ms, in_tok, out_tok)

    def close(self) -> None:
        if self.persist:
            trace.end_call(self.call_id)
