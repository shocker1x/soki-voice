"""List Cartesia voices for an accent, so you can pick one for TTS_VOICE_<ACCENT>.

Usage: python scripts/list_voices.py british      (or american / indian / hindi)
Uses CARTESIA_API_KEY from .env. Listing voices does not synthesize audio.
Open the preview links to listen before choosing.
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import ACCENTS, settings  # noqa: E402

API = "https://api.cartesia.ai/voices"
VERSION = "2026-08-14"


def main() -> None:
    accent = (sys.argv[1] if len(sys.argv) > 1 else settings.accent).lower()
    locales = {**ACCENTS, "hindi": "hi"}
    if accent not in locales:
        raise SystemExit(f"choose one of {', '.join(locales)}")
    if not settings.cartesia_api_key:
        raise SystemExit("CARTESIA_API_KEY is not set in .env")
    locale = locales[accent]

    params = urllib.parse.urlencode({"language": locale, "limit": 100, "expand[]": "preview_file_url"})
    req = urllib.request.Request(f"{API}?{params}", headers={
        "Authorization": f"Bearer {settings.cartesia_api_key}", "Cartesia-Version": VERSION})
    with urllib.request.urlopen(req, timeout=20) as resp:
        voices = json.load(resp)["data"]

    # Prefer voices whose accent is native to the locale, then public ones.
    def native(v: dict) -> bool:
        return any(a.get("locale", "").lower().replace("_", "-").startswith(locale.lower()) and a.get("is_native")
                   for a in v.get("accents") or [])

    voices = [v for v in voices if v.get("status", "active") == "active"]
    voices.sort(key=lambda v: (not native(v), v.get("access") != "public", v.get("name", "")))
    print(f"{len(voices)} voices for {accent} ({locale}). Native accents first.\n")
    for v in voices[:25]:
        flag = "native" if native(v) else "      "
        print(f"{v['id']}  {flag}  {v.get('gender') or '':<10} {v.get('name', '')}")
        if v.get("tagline"):
            print(f"{'':38}{v['tagline'][:80]}")
        if v.get("preview_file_url"):
            print(f"{'':38}preview: {v['preview_file_url']}")
    setting = "AGENT_LANGUAGE=hindi" if accent == "hindi" else f"ACCENT={accent}"
    print(f"\nPut your pick in .env as TTS_VOICE_{accent.upper()}=<id> and set {setting}")


if __name__ == "__main__":
    main()
