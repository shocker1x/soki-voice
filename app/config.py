"""All tunable settings in one place. Values come from environment variables (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


ACCENTS = {"american": "en-US", "british": "en-GB", "indian": "en-IN"}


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
    # Conversation language: english | hindi. Hindi switches STT, TTS, prompt and greeting.
    agent_language: str = os.getenv("AGENT_LANGUAGE", "english").strip().lower()
    # STT_LANGUAGE / TTS_MODEL apply to English only; Hindi has its own so an old
    # English .env can't silently put Hindi calls through English speech-to-text.
    _stt_language: str = os.getenv("STT_LANGUAGE", "")
    _stt_language_hindi: str = os.getenv("STT_LANGUAGE_HINDI", "hi")
    _tts_model_hindi: str = os.getenv("TTS_MODEL_HINDI", "sonic-3.6")
    llm_model: str = os.getenv("LLM_MODEL", "claude-haiku-4-5")
    llm_max_tokens: int = int(os.getenv("LLM_MAX_TOKENS", "300"))
    tts_provider: str = os.getenv("TTS_PROVIDER", "cartesia")  # cartesia | deepgram
    _tts_model: str = os.getenv("TTS_MODEL", "")
    # Agent accent: american | british | indian. Each maps to a Cartesia voice ID.
    # Find IDs with: python scripts/list_voices.py british
    accent: str = os.getenv("ACCENT", "american").strip().lower()
    _voice_default: str = os.getenv("TTS_VOICE", "f786b574-daa5-4673-aa0c-cbe3e8534c02")
    voice_american: str = os.getenv("TTS_VOICE_AMERICAN", "")
    voice_british: str = os.getenv("TTS_VOICE_BRITISH", "")
    voice_indian: str = os.getenv("TTS_VOICE_INDIAN", "")
    voice_hindi: str = os.getenv("TTS_VOICE_HINDI", "")
    # Soki's gender. Must match the chosen voice; Hindi verbs agree with the speaker.
    agent_gender: str = os.getenv("AGENT_GENDER", "female").strip().lower()
    greeting_hindi: str = os.getenv("GREETING_HINDI", "")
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
    def is_hindi(self) -> bool:
        if self.agent_language not in ("english", "hindi"):
            raise SystemExit(f"AGENT_LANGUAGE must be english or hindi, got {self.agent_language!r}")
        return self.agent_language == "hindi"

    @property
    def stt_language(self) -> str:
        return self._stt_language_hindi if self.is_hindi else (self._stt_language or "en")

    @property
    def tts_model(self) -> str:
        # Hindi needs a model that supports it; sonic-3.6 does (incl. romanized Hindi).
        return self._tts_model_hindi if self.is_hindi else (self._tts_model or "sonic-3")

    @property
    def tts_language(self) -> str:
        return "hi" if self.is_hindi else "en"

    @property
    def greetings(self) -> list[str]:
        if self.agent_gender not in ("female", "male"):
            raise SystemExit(f"AGENT_GENDER must be female or male, got {self.agent_gender!r}")
        default_hindi = ("नमस्ते, Soki Rugs में कॉल करने के लिए धन्यवाद। मैं Soki बोल {r} हूँ। "
                         "बताइए, मैं आपकी क्या मदद कर {s} हूँ?").format(
            r="रही" if self.agent_gender == "female" else "रहा",
            s="सकती" if self.agent_gender == "female" else "सकता")
        raw = (self.greeting_hindi or default_hindi) if self.is_hindi else self.greeting
        return [g.strip() for g in raw.split("|") if g.strip()]

    @property
    def tts_voice(self) -> str:
        """Voice for the chosen accent. American falls back to TTS_VOICE; others must be set,
        because silently using an American voice for ACCENT=british would be misleading."""
        if self.is_hindi:
            if not self.voice_hindi:
                raise SystemExit("Set TTS_VOICE_HINDI in .env. Find one with: python scripts/list_voices.py hindi")
            return self.voice_hindi
        if self.accent not in ACCENTS:
            raise SystemExit(f"ACCENT must be one of {', '.join(ACCENTS)}, got {self.accent!r}")
        voice = {"american": self.voice_american or self._voice_default,
                 "british": self.voice_british, "indian": self.voice_indian}[self.accent]
        if not voice:
            raise SystemExit(f"Set TTS_VOICE_{self.accent.upper()} in .env. "
                             f"Find one with: python scripts/list_voices.py {self.accent}")
        return voice

    def _voice_or_none(self) -> str | None:
        # The web app also snapshots config but never speaks; don't crash it over a voice.
        try:
            return self.tts_voice if self.tts_provider == "cartesia" else None
        except SystemExit:
            return None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "voice_traces.db"

    def snapshot(self) -> dict[str, object]:
        """Config stored with each call. Never includes secrets."""
        return {
            "stt_model": self.stt_model, "stt_language": self.stt_language,
            "llm_model": self.llm_model, "tts_provider": self.tts_provider,
            "tts_model": self.tts_model if self.tts_provider == "cartesia" else self.deepgram_tts_model,
            "agent_language": self.agent_language, "agent_gender": self.agent_gender, "accent": self.accent, "tts_voice": self._voice_or_none(),
            "turn_detection": self.turn_detection,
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
