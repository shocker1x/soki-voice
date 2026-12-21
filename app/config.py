"""All tunable settings in one place. Values come from environment variables (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


@dataclass(frozen=True)
class AppConfig:
    app_env: str = os.getenv("APP_ENV", "development")
    # Vercel's filesystem is read-only except /tmp (and /tmp is wiped between runs).
    data_dir: Path = Path(os.getenv("APP_DATA_DIR", "/tmp/soki-data" if os.getenv("VERCEL") else "./data"))

    # Passcode gate for the hosted demo. Empty = no gate (local dev).
    access_passcode: str = os.getenv("ACCESS_PASSCODE", "")
    access_secret: str = os.getenv("ACCESS_SECRET", "")

    # LiveKit
    livekit_url: str = os.getenv("LIVEKIT_URL", "")
    livekit_api_key: str = os.getenv("LIVEKIT_API_KEY", "")
    livekit_api_secret: str = os.getenv("LIVEKIT_API_SECRET", "")
    agent_name: str = os.getenv("AGENT_NAME", "soki-support")

    # Provider keys
    deepgram_api_key: str = os.getenv("DEEPGRAM_API_KEY", "")
    cartesia_api_key: str = os.getenv("CARTESIA_API_KEY", "")
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")

    # Models and voices (swap here, never in code)
    stt_model: str = os.getenv("STT_MODEL", "nova-3")
    stt_language: str = os.getenv("STT_LANGUAGE", "en")
    llm_model: str = os.getenv("LLM_MODEL", "claude-haiku-4-5")
    llm_max_tokens: int = int(os.getenv("LLM_MAX_TOKENS", "300"))
    tts_provider: str = os.getenv("TTS_PROVIDER", "cartesia")  # cartesia | deepgram
    tts_model: str = os.getenv("TTS_MODEL", "sonic-3")
    tts_voice: str = os.getenv("TTS_VOICE", "f786b574-daa5-4673-aa0c-cbe3e8534c02")
    deepgram_tts_model: str = os.getenv("DEEPGRAM_TTS_MODEL", "aura-2-thalia-en")

    # Turn-taking (Phase 4 compares these)
    turn_detection: str = os.getenv("TURN_DETECTION", "semantic")  # vad | semantic
    allow_interruptions: bool = _bool("ALLOW_INTERRUPTIONS", "true")
    # How long to wait after the caller stops before replying (seconds).
    # min: wait when the turn detector is confident they're done.
    # max: longest wait when it thinks they may continue ("my order is... um").
    min_endpointing_delay: float = float(os.getenv("MIN_ENDPOINTING_DELAY", "0.7"))
    max_endpointing_delay: float = float(os.getenv("MAX_ENDPOINTING_DELAY", "1.6"))
    # Start the LLM before the turn is confirmed; discarded if the caller keeps talking.
    preemptive_generation: bool = _bool("PREEMPTIVE_GENERATION", "true")

    # Pipe-separated; one is picked at random per call so repeat callers don't hear a script.
    greeting: str = os.getenv("GREETING", "Hi, thanks for calling Soki Rugs, this is Soki. How can I help?|"
                              "Hey there, you've reached Soki Rugs. This is Soki, what can I do for you?|"
                              "Hi, Soki Rugs, Soki speaking. How can I help you today?")

    # Human-feel layer (each can be switched off to measure its effect)
    human_style: bool = _bool("HUMAN_STYLE", "true")          # conversational prompt section
    background_audio: bool = _bool("BACKGROUND_AUDIO", "true")  # office ambience + typing while thinking
    ambient_volume: float = float(os.getenv("AMBIENT_VOLUME", "0.35"))
    typing_volume: float = float(os.getenv("TYPING_VOLUME", "0.35"))
    typing_probability: float = float(os.getenv("TYPING_PROBABILITY", "0.15"))  # 0 = never

    # Demo safety: cap call length so a public demo cannot run up a bill
    max_call_seconds: int = int(os.getenv("MAX_CALL_SECONDS", "300"))

    # Free-text label stored with every call so before/after comparisons are valid
    run_label: str = os.getenv("RUN_LABEL", "baseline")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "voice_traces.db"

    def snapshot(self) -> dict[str, object]:
        """Config stored with each call. Never includes secrets."""
        return {
            "stt_model": self.stt_model, "stt_language": self.stt_language,
            "llm_model": self.llm_model, "tts_provider": self.tts_provider,
            "tts_model": self.tts_model if self.tts_provider == "cartesia" else self.deepgram_tts_model,
            "tts_voice": self.tts_voice, "turn_detection": self.turn_detection,
            "allow_interruptions": self.allow_interruptions, "run_label": self.run_label,
            "min_endpointing_delay": self.min_endpointing_delay, "max_endpointing_delay": self.max_endpointing_delay,
            "preemptive_generation": self.preemptive_generation,
            "human_style": self.human_style, "background_audio": self.background_audio,
        }

    def missing_voice_keys(self) -> list[str]:
        needed = {"LIVEKIT_URL": self.livekit_url, "LIVEKIT_API_KEY": self.livekit_api_key,
                  "LIVEKIT_API_SECRET": self.livekit_api_secret, "DEEPGRAM_API_KEY": self.deepgram_api_key,
                  "ANTHROPIC_API_KEY": self.anthropic_api_key}
        if self.tts_provider == "cartesia":
            needed["CARTESIA_API_KEY"] = self.cartesia_api_key
        return [k for k, v in needed.items() if not v]


settings = AppConfig()
