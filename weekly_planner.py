#!/usr/bin/env python3
"""weekly_planner.py — pull this week's trending stories and produce
next week's slot 2/3/4 cues, then write current_week.json (consumed by
build_calendar.py).

Identity, voice, search queries, and rules are loaded from profile.json.
Theme rotation is loaded from schedule.json's weekly_themes.

Calls Claude with web_search + structured output. Adaptive thinking,
high effort. Streams to avoid SDK timeouts.

Usage:
    export ANTHROPIC_API_KEY=...
    python3 weekly_planner.py                       # plan for next Monday
    python3 weekly_planner.py --start 2026-05-04
    python3 weekly_planner.py --theme-index 2       # force theme
    python3 weekly_planner.py --dry-run             # print prompt, don't call
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
DEFAULT_OUT = ROOT / "current_week.json"
PROFILE_PATH = ROOT / "profile.json"
SCHEDULE_PATH = ROOT / "schedule.json"
MODEL = "claude-opus-4-7"


SCHEMA = {
    "type": "object",
    "properties": {
        "theme_name": {"type": "string"},
        "sunday_thread_topic": {
            "type": "string",
            "description": "Topic for Sunday's thread. Can refine the original theme suggestion using current stories.",
        },
        "week_starts_on": {
            "type": "string",
            "description": "Monday of the planned week, YYYY-MM-DD",
        },
        "trending_stories": {
            "type": "array",
            "description": "5-10 named real stories from the past 7 days that informed the cues. Each item: entity/event + 1-line angle.",
            "items": {"type": "string"},
        },
        "day_cues": {
            "type": "array",
            "description": "Six entries, weekday 0 (Mon) through 5 (Sat).",
            "items": {
                "type": "object",
                "properties": {
                    "weekday": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
                    "slot2_cue": {"type": "string"},
                    "slot3_cue": {"type": "string"},
                    "slot4_cue": {"type": "string"},
                },
                "required": ["weekday", "slot2_cue", "slot3_cue", "slot4_cue"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["theme_name", "sunday_thread_topic", "week_starts_on", "trending_stories", "day_cues"],
    "additionalProperties": False,
}


def _load_json(path: Path, hint: str) -> dict:
    if not path.exists():
        sys.exit(f"{path.name} not found. {hint}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"{path.name} is not valid JSON: {e}")


def load_profile() -> dict:
    return _load_json(
        PROFILE_PATH,
        "Run: cp profile.example.json profile.json — then edit it.",
    )


def load_schedule() -> dict:
    return _load_json(
        SCHEDULE_PATH,
        "Run: cp schedule.example.json schedule.json — then edit it.",
    )


def slot_times_from_schedule(schedule: dict) -> dict[int, str]:
    return {i + 1: slot["time"] for i, slot in enumerate(schedule.get("daily_slots", []))}


def build_system(profile: dict, slot_times: dict[int, str]) -> str:
    name = profile["name"]
    handle = profile["handle"]
    bio = profile["bio_paragraph"]
    domain = profile["domain_descriptor"]
    topics = profile["slot_topics"]
    numbered_rules = "\n".join(f"{i + 1}. {r}" for i, r in enumerate(profile["rules"]))
    return f"""You are a content planning agent for {name} (X handle: {handle}).

{bio}

{name} posts to X five times a day on a fixed slot structure:
  Slot 1 — {slot_times[1]} — {topics['1']}
  Slot 2 — {slot_times[2]} — {topics['2']} (your job: produce cue)
  Slot 3 — {slot_times[3]} — {topics['3']} (your job: produce cue)
  Slot 4 — {slot_times[4]} — {topics['4']} (your job: produce cue)
  Slot 5 — {slot_times[5]} — {topics['5']}

Your job: produce specific cues for slots 2, 3, and 4 for Monday through Saturday of the upcoming week, grounded in this week's actual trending {domain} stories. (Sunday is thread day — handled separately.)

ABSOLUTE RULES (non-negotiable):
{numbered_rules}

OUTPUT: a single JSON object matching the supplied schema. Six day_cues entries — weekday 0 (Monday) through 5 (Saturday). Skip weekday 6 (Sunday)."""


def next_monday(after: date) -> date:
    """Strictly the next Monday after `after` (never `after` itself)."""
    delta = (0 - after.weekday()) % 7
    if delta == 0:
        delta = 7
    return after + timedelta(days=delta)


def build_user_prompt(theme: dict, monday: date, today: date,
                      search_queries: list[str]) -> str:
    items = sorted(theme["cues"].items(), key=lambda kv: int(kv[0]))
    cue_lines = "\n".join(
        f"  weekday {int(wd)} (Mon-Sat): slot2={c[0]} | slot3={c[1]} | slot4={c[2]}"
        for wd, c in items
    )
    numbered_queries = "\n".join(
        f"  {i + 1}. {q}" for i, q in enumerate(search_queries)
    )
    return f"""Today is {today.isoformat()}. Plan for the week starting Monday {monday.isoformat()}.

This week's theme: "{theme['name']}"
Original Sunday thread suggestion: "{theme['sunday_thread']}"

Original template cues (for structural reference — REPLACE these with current stories):
{cue_lines}

Use web_search to find, from the past 7 days:
{numbered_queries}

Then produce day_cues for Mon-Sat per the system rules. Set week_starts_on to {monday.isoformat()}. Use the original template cues only as a structural guide for *what kind* of post each slot is — the actual content must come from current stories."""


def call_planner(profile: dict, schedule: dict, theme: dict,
                 monday: date, dry_run: bool) -> dict:
    today = date.today()
    slot_times = slot_times_from_schedule(schedule)
    system_prompt = build_system(profile, slot_times)
    user_prompt = build_user_prompt(theme, monday, today, profile["search_queries"])

    if dry_run:
        print("=== SYSTEM ===")
        print(system_prompt)
        print("\n=== USER ===")
        print(user_prompt)
        print("\n=== (dry-run, no API call) ===")
        return {}

    try:
        import anthropic
        import httpx
    except ImportError:
        sys.exit("Missing dependency. Install with: pip install -r requirements.txt")

    # SDK default read timeout is 5s per SSE chunk — web_search pauses can exceed
    # that while server-side queries run. Bump to 180s.
    client = anthropic.Anthropic(
        timeout=httpx.Timeout(600.0, read=180.0, write=30.0, connect=10.0),
    )
    messages = [{"role": "user", "content": user_prompt}]
    tools = [{"type": "web_search_20260209", "name": "web_search"}]

    for attempt in range(5):
        with client.messages.stream(
            model=MODEL,
            max_tokens=16000,
            system=system_prompt,
            messages=messages,
            tools=tools,
            thinking={"type": "adaptive"},
            output_config={
                "effort": "high",
                "format": {"type": "json_schema", "schema": SCHEMA},
            },
        ) as stream:
            for _ in stream.text_stream:
                pass
            response = stream.get_final_message()

        if response.stop_reason == "pause_turn":
            messages = [
                {"role": "user", "content": user_prompt},
                {"role": "assistant", "content": response.content},
            ]
            continue

        text_blocks = [b for b in response.content if b.type == "text"]
        if not text_blocks:
            raise RuntimeError(
                f"No text output from model. stop_reason={response.stop_reason}"
            )
        return json.loads(text_blocks[-1].text)

    raise RuntimeError("Hit max continuations (5) without final answer")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start", default=None,
                   help="Monday of target week (YYYY-MM-DD). Default: next Monday.")
    p.add_argument("--theme-index", type=int, default=None,
                   help="0..N-1, picks theme from schedule.json. Default: ISO week mod len(themes).")
    p.add_argument("--out", default=str(DEFAULT_OUT))
    p.add_argument("--dry-run", action="store_true",
                   help="Print prompt and exit without calling the API.")
    args = p.parse_args()

    monday = date.fromisoformat(args.start) if args.start else next_monday(date.today())
    if monday.weekday() != 0:
        sys.exit(f"--start must be a Monday; {monday.isoformat()} is {monday.strftime('%A')}")

    profile = load_profile()
    schedule = load_schedule()
    themes = schedule.get("weekly_themes", [])
    if not themes:
        sys.exit("schedule.json has no weekly_themes.")

    theme_index = args.theme_index
    if theme_index is None:
        theme_index = monday.isocalendar().week % len(themes)
    theme = themes[theme_index % len(themes)]

    if not args.dry_run and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY not set. Add it to your shell rc or pass --dry-run.")

    print(f"Planning week of {monday} (Mon)")
    print(f"  Theme [{theme_index}]: {theme['name']}")
    if not args.dry_run:
        print(f"  Calling {MODEL} with web_search (30-90s)...")

    plan = call_planner(profile, schedule, theme, monday, args.dry_run)
    if args.dry_run:
        return

    Path(args.out).write_text(json.dumps(plan, indent=2), encoding="utf-8")
    print(f"\nWrote {args.out}")
    print(f"  Theme:   {plan.get('theme_name', '?')}")
    print(f"  Stories: {len(plan.get('trending_stories', []))}")
    print(f"  Cues:    {len(plan.get('day_cues', []))} days")
    print(f"\nNext: python3 build_calendar.py --start {monday} --weeks 1 && bash publish.sh")


if __name__ == "__main__":
    main()
