#!/usr/bin/env python3
"""build_calendar.py — generate content_schedule.ics for the next N weeks.

Subscribe to the .ics on your phone so each day shows the slot prompts.
Daily slots, Sunday block, weekly themes, and timezone come from schedule.json.

Usage:
    python3 build_calendar.py                    # 4 weeks from today
    python3 build_calendar.py --weeks 8
    python3 build_calendar.py --start 2026-05-04 --weeks 4
    python3 build_calendar.py --tz Europe/Madrid --out content_schedule.ics
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
DEFAULT_OUT = ROOT / "content_schedule.ics"
OVERRIDES_PATH = ROOT / "current_week.json"
SCHEDULE_PATH = ROOT / "schedule.json"


# ---------- config loaders ----------

def load_schedule() -> dict:
    if not SCHEDULE_PATH.exists():
        sys.exit(
            "schedule.json not found. "
            "Run: cp schedule.example.json schedule.json — then edit it."
        )
    try:
        return json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"schedule.json is not valid JSON: {e}")


def daily_slots_from(schedule: dict) -> list[tuple]:
    """Return list of (time, dur_min, summary, description) tuples."""
    return [
        (s["time"], s["duration_min"], s["summary"], s["description"])
        for s in schedule.get("daily_slots", [])
    ]


def sunday_events_from(schedule: dict) -> list[tuple]:
    """Return list of (time, dur_min, kind, summary, description) tuples."""
    return [
        (s["time"], s["duration_min"], s["kind"], s["summary"], s["description"])
        for s in schedule.get("sunday_events", [])
    ]


def weekly_themes_from(schedule: dict) -> list[dict]:
    """Convert string-keyed cues to int-keyed for internal use."""
    themes = []
    for raw in schedule.get("weekly_themes", []):
        cues = {int(k): tuple(v) for k, v in raw.get("cues", {}).items()}
        themes.append({
            "name": raw["name"],
            "sunday_thread": raw["sunday_thread"],
            "cues": cues,
        })
    return themes


# ---------- ICS helpers ----------

def escape(s: str) -> str:
    return (s.replace("\\", "\\\\")
             .replace(";", "\\;")
             .replace(",", "\\,")
             .replace("\n", "\\n"))


def fold(line: str) -> str:
    """RFC 5545 line folding (~73 chars)."""
    if len(line) <= 73:
        return line
    parts: list[str] = []
    i = 0
    while i < len(line):
        chunk = line[i:i + 73]
        parts.append(chunk if i == 0 else " " + chunk)
        i += 73
    return "\r\n".join(parts)


def vtimezone(tz: str) -> list[str]:
    """Minimal VTIMEZONE for Europe/* (CET/CEST). Other TZs still work — most clients use TZID."""
    return [
        "BEGIN:VTIMEZONE",
        f"TZID:{tz}",
        "BEGIN:STANDARD",
        "DTSTART:19701025T030000",
        "TZOFFSETFROM:+0200",
        "TZOFFSETTO:+0100",
        "TZNAME:CET",
        "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU",
        "END:STANDARD",
        "BEGIN:DAYLIGHT",
        "DTSTART:19700329T020000",
        "TZOFFSETFROM:+0100",
        "TZOFFSETTO:+0200",
        "TZNAME:CEST",
        "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU",
        "END:DAYLIGHT",
        "END:VTIMEZONE",
    ]


def emit_event(uid: str, dtstart_local: datetime, dur_min: int,
               summary: str, description: str, tz: str) -> list[str]:
    dtend = dtstart_local + timedelta(minutes=dur_min)
    dtstamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    fmt = "%Y%m%dT%H%M%S"
    return [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{dtstamp}",
        f"DTSTART;TZID={tz}:{dtstart_local.strftime(fmt)}",
        f"DTEND;TZID={tz}:{dtend.strftime(fmt)}",
        fold(f"SUMMARY:{escape(summary)}"),
        fold(f"DESCRIPTION:{escape(description)}"),
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        "DESCRIPTION:Time to post",
        "TRIGGER:-PT15M",
        "END:VALARM",
        "END:VEVENT",
    ]


# ---------- overrides ----------

def load_overrides() -> dict | None:
    """Load weekly_planner.py output if present; returns None on missing/invalid."""
    if not OVERRIDES_PATH.exists():
        return None
    try:
        return json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        print(f"Warning: ignoring {OVERRIDES_PATH.name}: {e}", file=sys.stderr)
        return None


def parse_override_monday(overrides: dict) -> date | None:
    try:
        return date.fromisoformat(overrides["week_starts_on"])
    except (KeyError, ValueError, TypeError):
        return None


# ---------- generator ----------

def build(start: date, weeks: int, tz: str, schedule: dict) -> str:
    daily_slots = daily_slots_from(schedule)
    sunday_events = sunday_events_from(schedule)
    themes = weekly_themes_from(schedule)
    if not daily_slots:
        sys.exit("schedule.json has no daily_slots.")
    if not themes:
        sys.exit("schedule.json has no weekly_themes.")

    # Snap to the Monday of the week containing `start` so cues align to weekday.
    start = start - timedelta(days=start.weekday())

    overrides = load_overrides()
    override_monday = parse_override_monday(overrides) if overrides else None

    out: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//content-engine//calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Content Schedule",
        f"X-WR-TIMEZONE:{tz}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT12H",
        "X-PUBLISHED-TTL:PT12H",
    ]
    out += vtimezone(tz)

    for week_idx in range(weeks):
        wdef = themes[week_idx % len(themes)]
        this_monday = start + timedelta(days=week_idx * 7)

        if overrides and override_monday == this_monday:
            ov_day = {}
            for dc in overrides.get("day_cues", []):
                if "weekday" not in dc:
                    continue
                # Accept both new (slot{N}_cue) and legacy (slot2_defi_risk etc.) field names.
                s2 = dc.get("slot2_cue", dc.get("slot2_defi_risk"))
                s3 = dc.get("slot3_cue", dc.get("slot3_builder"))
                s4 = dc.get("slot4_cue", dc.get("slot4_opinion"))
                if s2 is None or s3 is None or s4 is None:
                    continue
                ov_day[int(dc["weekday"])] = (s2, s3, s4)
            week_cues = {**wdef["cues"], **ov_day}
            sunday_thread = overrides.get("sunday_thread_topic", wdef["sunday_thread"])
        else:
            week_cues = wdef["cues"]
            sunday_thread = wdef["sunday_thread"]

        for day_offset in range(7):
            d = this_monday + timedelta(days=day_offset)
            wd = d.weekday()
            datestr = d.strftime("%Y%m%d")

            if wd == 6:  # Sunday
                for hhmm, dur, kind, sum_t, desc_t in sunday_events:
                    h, m = map(int, hhmm.split(":"))
                    dt_local = datetime(d.year, d.month, d.day, h, m)
                    summary = sum_t.format(thread=sunday_thread)
                    desc = desc_t.format(thread=sunday_thread)
                    uid = f"sun-{kind}-{datestr}@content-engine"
                    out += emit_event(uid, dt_local, dur, summary, desc, tz)
            else:
                cues = week_cues.get(wd, ("",) * max(0, len(daily_slots) - 2))
                for slot_idx, (hhmm, dur, sum_t, desc_t) in enumerate(daily_slots):
                    cue = cues[slot_idx - 1] if 1 <= slot_idx <= 3 and slot_idx - 1 < len(cues) else ""
                    h, m = map(int, hhmm.split(":"))
                    dt_local = datetime(d.year, d.month, d.day, h, m)
                    summary = sum_t.format(cue=cue) if "{cue}" in sum_t else sum_t
                    desc = desc_t.format(cue=cue) if "{cue}" in desc_t else desc_t
                    uid = f"slot{slot_idx + 1}-{datestr}@content-engine"
                    out += emit_event(uid, dt_local, dur, summary, desc, tz)

    out.append("END:VCALENDAR")
    return "\r\n".join(out) + "\r\n"


# ---------- main ----------

def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--start", default=None, help="Start date YYYY-MM-DD (default: today)")
    p.add_argument("--weeks", type=int, default=4)
    p.add_argument("--tz", default=None, help="Override schedule.json's timezone")
    p.add_argument("--out", default=str(DEFAULT_OUT))
    args = p.parse_args()

    schedule = load_schedule()
    tz = args.tz or schedule.get("timezone", "Europe/Berlin")

    start = date.fromisoformat(args.start) if args.start else date.today()
    ics = build(start, args.weeks, tz, schedule)
    Path(args.out).write_text(ics, encoding="utf-8")

    daily_slots_count = len(daily_slots_from(schedule))
    sunday_events_count = len(sunday_events_from(schedule))
    weekday_events = args.weeks * 6 * daily_slots_count
    sunday_events = args.weeks * sunday_events_count
    total = weekday_events + sunday_events

    print(f"Wrote {args.out}")
    print(f"  {args.weeks} weeks · start {start} · TZ {tz}")
    print(f"  {total} events ({weekday_events} weekday + {sunday_events} Sunday)")
    print()
    print("Get it onto your phone — pick one:")
    print()
    print("  A) One-shot import (simplest, no hosting):")
    print(f"     AirDrop {Path(args.out).name} to your iPhone, tap to import.")
    print("     Re-run + re-import to refresh.")
    print()
    print("  B) Live subscription via GitHub Gist (recommended):")
    print("     bash publish.sh")
    print("     Then on iPhone: Settings → Calendar → Accounts → Add Account →")
    print("     Other → Add Subscribed Calendar → paste the URL it prints.")
    print()
    print("  C) Re-run weekly to roll the window forward:")
    print("     Add a launchd / cron job, or just run sunday_run.sh each Sunday.")


if __name__ == "__main__":
    main()
