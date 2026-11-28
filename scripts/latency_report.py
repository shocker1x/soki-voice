"""Print p50/p95 per pipeline stage from recorded voice turns.

Usage: python scripts/latency_report.py [--label baseline] [--min-turns 30]
Only real measured turns are used (rows where the value is not NULL).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.trace import connect  # noqa: E402

STAGES = ["end_of_turn_ms", "stt_ms", "llm_ttft_ms", "tts_ttfb_ms", "tool_ms", "playback_ms", "e2e_ms"]


def pct(values: list[float], p: float) -> float:
    # Nearest-rank percentile; simple and easy to explain.
    s = sorted(values)
    k = max(0, min(len(s) - 1, round(p / 100 * len(s) + 0.5) - 1))
    return s[k]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", help="only calls whose config run_label matches")
    ap.add_argument("--min-turns", type=int, default=30)
    args = ap.parse_args()

    with connect() as conn:
        rows = conn.execute("SELECT t.*, c.config FROM turns t JOIN calls c ON c.id=t.call_id WHERE c.source='livekit'").fetchall()
    # Exclude the greeting: it includes cold-start connection setup, not a reply to the caller.
    rows = [r for r in rows if not json.loads(r["extra"] or "{}").get("is_greeting")]
    if args.label:
        rows = [r for r in rows if json.loads(r["config"]).get("run_label") == args.label]

    n_turns = sum(1 for r in rows if r["e2e_ms"] is not None)
    print(f"Voice turns with e2e measured: {n_turns}" + (f" (label={args.label})" if args.label else ""))
    if n_turns < args.min_turns:
        print(f"WARNING: fewer than {args.min_turns} turns; not enough for a baseline table yet.")

    print(f"{'stage':<16}{'n':>5}{'p50':>9}{'p95':>9}{'mean':>9}")
    for stage in STAGES:
        vals = [r[stage] for r in rows if r[stage] is not None]
        if not vals:
            print(f"{stage:<16}{0:>5}{'-':>9}{'-':>9}{'-':>9}")
            continue
        print(f"{stage:<16}{len(vals):>5}{pct(vals, 50):>9.0f}{pct(vals, 95):>9.0f}{statistics.mean(vals):>9.0f}")


if __name__ == "__main__":
    main()
