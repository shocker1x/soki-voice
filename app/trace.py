"""SQLite trace store: one row per call, per turn, per tool call, plus usage.

Per-turn latency fields map to section 4 of the plan. Most come from LiveKit's
per-message metrics (ChatMessage.metrics); values are stored in milliseconds.
Columns stay NULL when a value was not measured. We never fill in guesses.
"""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any

from app.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    source TEXT NOT NULL,              -- livekit | text | simulator
    config TEXT NOT NULL DEFAULT '{}', -- models, voices, flags (no secrets)
    environment TEXT                   -- network / machine note for honest reporting
);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id TEXT NOT NULL,
    turn_index INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    user_text TEXT,
    agent_text TEXT,
    interrupted INTEGER DEFAULT 0,
    -- wall-clock timestamps (unix seconds) where available
    t_user_speech_start REAL,
    t_user_speech_end REAL,
    t_agent_speech_start REAL,
    -- derived stage durations in ms
    end_of_turn_ms REAL,       -- speech end -> turn confirmed
    stt_ms REAL,               -- speech end -> final transcript
    on_turn_completed_ms REAL, -- our hook time after the turn
    llm_ttft_ms REAL,          -- LLM time to first token
    tts_ttfb_ms REAL,          -- TTS time to first audio byte
    playback_ms REAL,          -- first audio -> playback start
    e2e_ms REAL,               -- user speech end -> agent audio starts (the headline number)
    tool_ms REAL,              -- sum of tool time in this turn
    extra TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS tool_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id TEXT NOT NULL,
    turn_index INTEGER,
    name TEXT NOT NULL,
    args TEXT,
    result TEXT,
    t_start REAL NOT NULL,
    t_end REAL NOT NULL,
    duration_ms REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    detail TEXT NOT NULL       -- raw usage dict: tokens, characters, audio seconds
);
"""


def connect() -> sqlite3.Connection:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def start_call(call_id: str, source: str, config: dict[str, Any], environment: str | None = None) -> None:
    with connect() as conn:
        conn.execute("INSERT OR REPLACE INTO calls (id, started_at, source, config, environment) VALUES (?,?,?,?,?)",
                     (call_id, _now_iso(), source, json.dumps(config), environment))


def end_call(call_id: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE calls SET ended_at=? WHERE id=?", (_now_iso(), call_id))


def record_turn(call_id: str, turn_index: int, **fields: Any) -> int:
    allowed = {"user_text", "agent_text", "interrupted", "t_user_speech_start", "t_user_speech_end",
               "t_agent_speech_start", "end_of_turn_ms", "stt_ms", "on_turn_completed_ms", "llm_ttft_ms",
               "tts_ttfb_ms", "playback_ms", "e2e_ms", "tool_ms"}
    extra = {k: v for k, v in fields.items() if k not in allowed}
    cols = {k: v for k, v in fields.items() if k in allowed}
    cols.update(call_id=call_id, turn_index=turn_index, created_at=_now_iso(), extra=json.dumps(extra, default=str))
    names = ",".join(cols)
    marks = ",".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(f"INSERT INTO turns ({names}) VALUES ({marks})", tuple(cols.values()))
        return int(cur.lastrowid)


def append_agent_reply(row_id: int, text: str, followup_llm_ttft_ms: float | None, tool_ms: float | None) -> None:
    """Merge a follow-up agent message (after a tool call) into the same turn row."""
    with connect() as conn:
        row = conn.execute("SELECT agent_text, extra FROM turns WHERE id=?", (row_id,)).fetchone()
        extra = json.loads(row["extra"] or "{}")
        extra.setdefault("followup_llm_ttft_ms", []).append(followup_llm_ttft_ms)
        conn.execute("UPDATE turns SET agent_text=?, tool_ms=?, extra=? WHERE id=?",
                     (" ".join(x for x in (row["agent_text"], text) if x), tool_ms, json.dumps(extra), row_id))


def record_tool_call(call_id: str, turn_index: int | None, name: str, args: dict, result: Any,
                     t_start: float, t_end: float) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO tool_calls (call_id, turn_index, name, args, result, t_start, t_end, duration_ms) "
                     "VALUES (?,?,?,?,?,?,?,?)",
                     (call_id, turn_index, name, json.dumps(args, default=str), json.dumps(result, default=str),
                      t_start, t_end, (t_end - t_start) * 1000))


def record_usage(call_id: str, provider: str | None, model: str | None, detail: dict[str, Any]) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO usage (call_id, provider, model, detail) VALUES (?,?,?,?)",
                     (call_id, provider, model, json.dumps(detail, default=str)))


def tool_time_for_turn(call_id: str, turn_index: int) -> float | None:
    with connect() as conn:
        row = conn.execute("SELECT SUM(duration_ms) s FROM tool_calls WHERE call_id=? AND turn_index=?",
                           (call_id, turn_index)).fetchone()
    return row["s"]


def list_calls(limit: int = 50) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT c.*, COUNT(t.id) turns, AVG(t.e2e_ms) avg_e2e_ms FROM calls c "
            "LEFT JOIN turns t ON t.call_id=c.id GROUP BY c.id ORDER BY c.started_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_call(call_id: str) -> dict[str, Any]:
    with connect() as conn:
        call = conn.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
        turns = conn.execute("SELECT * FROM turns WHERE call_id=? ORDER BY turn_index", (call_id,)).fetchall()
        tools = conn.execute("SELECT * FROM tool_calls WHERE call_id=? ORDER BY t_start", (call_id,)).fetchall()
        usage = conn.execute("SELECT * FROM usage WHERE call_id=?", (call_id,)).fetchall()
    return {"call": dict(call) if call else None, "turns": [dict(r) for r in turns],
            "tool_calls": [dict(r) for r in tools], "usage": [dict(r) for r in usage]}


class ToolTimer:
    """Context manager that records a tool call with start/end timestamps."""

    def __init__(self, call_id: str, turn_index: int | None, name: str, args: dict):
        self.call_id, self.turn_index, self.name, self.args = call_id, turn_index, name, args
        self.result: Any = None

    def __enter__(self) -> "ToolTimer":
        self.t_start = time.time()
        return self

    def __exit__(self, *exc: Any) -> None:
        record_tool_call(self.call_id, self.turn_index, self.name, self.args, self.result, self.t_start, time.time())
