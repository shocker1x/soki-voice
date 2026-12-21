# Soki Voice Agent

A human-like voice support agent for a rug store (LiveKit Agents + Deepgram + Claude + Cartesia),
with per-stage latency tracing. Simulator, dashboard and Hinglish come in later phases.
See `voice-agent-plan.md` for the full plan.

## Layout

```
app/
  config.py          all models, voices and flags (from .env)
  prompts.py         speech-oriented system prompt
  tools.py           order / return / cancel / product / policy / escalate tools (mock data)
  data/mock_store.json
  brain.py           text-mode brain: Claude + tools, no audio (used by tests and simulator)
  livekit_worker.py  voice pipeline: STT -> LLM + tools -> TTS, writes per-turn traces
  trace.py           SQLite: calls, turns (stage timings), tool_calls, usage
  main.py            FastAPI: demo page, /api/token, /api/chat, /api/calls
  static/            browser demo (LiveKit call + text mode + calls table)
scripts/latency_report.py   p50/p95 per stage from real turns
tests/test_tools.py         deterministic tool tests (no keys)
tests/test_conversations.py 10 scripted text conversations (needs ANTHROPIC_API_KEY)
```

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-worker.txt
Copy-Item .env.example .env   # then fill in the keys
```

Set a spending limit on every provider dashboard before the first call.

## Run

Two terminals:

```powershell
# 1. the voice worker
python -m app.livekit_worker download-files   # first time only
python -m app.livekit_worker dev

# 2. the web app
python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000, press **Start call**, and talk (use a headset). Each call creates a new
room, the agent is dispatched into it, and every turn is saved with its stage timings.

## Tests

```powershell
pytest                                  # free: paid tests are skipped by default

# paid (real Anthropic API), opt-in only, capped at LLM_TEST_TOKEN_BUDGET tokens
$env:RUN_LLM_TESTS="1"; pytest tests/test_conversations.py -k order_status   # one script
$env:RUN_LLM_TESTS="1"; pytest tests/test_conversations.py                   # all 10
Remove-Item Env:RUN_LLM_TESTS
```

## Latency report

```powershell
python scripts/latency_report.py --label baseline
```

Stage columns: `end_of_turn_ms`, `stt_ms`, `llm_ttft_ms`, `tts_ttfb_ms`, `tool_ms`, `playback_ms`,
`e2e_ms` (end of caller speech to agent audio). Values come from LiveKit's per-message metrics;
missing values stay empty.

## Results

Only numbers from real runs go here. Note the machine and network with each table.

| Configuration | p50 e2e (ms) | p95 e2e (ms) | Turns | Notes |
|---|---|---|---|---|
| Baseline | | | | |

## Deploy the web app to Vercel (private, passcode-protected)

Vercel hosts the page and API only. The voice worker is a long-running process and
must run elsewhere (your machine, LiveKit Cloud agent hosting, Railway, Render, or a VPS).

1. Push the repo to GitHub and import it in Vercel (Framework preset: FastAPI or Other). Vercel auto-detects the `app` in `app/main.py`; no rewrites needed.
2. In Vercel, under Project Settings > Environment Variables, add: `ACCESS_PASSCODE`, `ACCESS_SECRET`,
   `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `ANTHROPIC_API_KEY`, `AGENT_NAME`, `LLM_MODEL`.
3. Deploy. Every route redirects to `/login` until the passcode is entered; the paid
   endpoints (`/api/token`, `/api/chat`) return 401 without it.
4. Run the worker with the same LiveKit keys so calls from the hosted page get an agent.

Notes: traces on Vercel live in `/tmp` and are wiped between runs. Changing `ACCESS_PASSCODE`
or `ACCESS_SECRET` logs everyone out. Five wrong attempts lock an IP out for 15 minutes.
