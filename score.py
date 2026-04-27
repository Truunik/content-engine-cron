#!/usr/bin/env python3
"""content-engine scorer.

Reads:
  data/x_raw/*.csv   — X analytics exports (drop them in)
  data/yt_raw/*.csv  — YouTube Studio exports (drop them in)
  tracker.csv        — canonical row store + manual overrides
  score_config.json  — pillar keywords + hook phrases

Writes:
  tracker.csv        — updated, deduped on post_url
  weekly_report.md   — top posts, pillar/hook breakdown, week-over-week

Run weekly:
    python3 score.py
"""

from __future__ import annotations

import csv
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
X_RAW = ROOT / "data" / "x_raw"
YT_RAW = ROOT / "data" / "yt_raw"
TRACKER = ROOT / "tracker.csv"
REPORT = ROOT / "weekly_report.md"
CONFIG_PATH = ROOT / "score_config.json"

TRACKER_FIELDS = [
    "date", "platform", "post_url", "text",
    "pillar", "format", "hook_type", "length_chars",
    "impressions", "engagements", "engagement_rate",
    "replies", "reposts", "likes", "bookmarks",
    "profile_visits", "new_follows", "url_clicks",
    "video_views", "watch_time_min",
    "score", "notes",
]


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        sys.exit(
            "score_config.json not found. "
            "Run: cp score_config.example.json score_config.json — then edit it."
        )
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"score_config.json is not valid JSON: {e}")


CONFIG = load_config()
PILLAR_KEYWORDS: dict[str, list[str]] = CONFIG.get("pillar_keywords", {})
HOOK_PHRASES: dict[str, list[str]] = CONFIG.get("hook_phrases", {})


# ---------- helpers ----------

def to_int(v) -> int:
    if v is None or v == "":
        return 0
    try:
        return int(float(str(v).replace(",", "")))
    except (ValueError, TypeError):
        return 0


def to_float(v) -> float:
    if v is None or v == "":
        return 0.0
    s = str(v).replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except (ValueError, TypeError):
        return 0.0


def score_row(r: dict) -> int:
    return (
        to_int(r.get("impressions"))
        + 20 * to_int(r.get("reposts"))
        + 15 * to_int(r.get("bookmarks"))
        + 10 * to_int(r.get("replies"))
        + 25 * to_int(r.get("new_follows"))
        + 5 * to_int(r.get("profile_visits"))
    )


def detect_pillar(text: str) -> str:
    t = (text or "").lower()
    for pillar, keys in PILLAR_KEYWORDS.items():
        if any(k in t for k in keys):
            return pillar
    return "other"


def detect_hook(text: str) -> str:
    t = (text or "").lower()
    if re.match(r"^\s*\d+[\.\)]", text or ""):
        return "list"
    for hook_name, phrases in HOOK_PHRASES.items():
        if any(k in t for k in phrases):
            return hook_name
    if "?" in (text or ""):
        return "question"
    return "story"


def parse_date(s: str):
    if not s:
        return None
    s = s.strip()
    fmts = (
        "%Y-%m-%d %H:%M:%S +0000",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%m/%d/%y",
    )
    for fmt in fmts:
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


# ---------- ingest ----------

def find_col(row: dict, *candidates: str) -> str:
    norm = {k.lower().strip(): k for k in row.keys()}
    for cand in candidates:
        c = cand.lower().strip()
        if c in norm:
            return row[norm[c]]
    return ""


def normalize_x_row(raw: dict) -> dict:
    text = find_col(raw, "Tweet text", "Post text", "text", "tweet text")
    permalink = find_col(raw, "Tweet permalink", "Post URL", "permalink", "url")
    if not permalink:
        tid = find_col(raw, "Tweet id", "Post id", "id")
        permalink = f"x_id:{tid}" if tid else ""
    time_str = find_col(raw, "time", "date", "created at", "timestamp")
    return {
        "date": time_str,
        "platform": "x",
        "post_url": permalink,
        "text": (text or "").replace("\n", " ").strip()[:280],
        "pillar": detect_pillar(text),
        "format": "single",
        "hook_type": detect_hook(text),
        "length_chars": len(text or ""),
        "impressions": to_int(find_col(raw, "impressions", "views")),
        "engagements": to_int(find_col(raw, "engagements", "total engagements")),
        "engagement_rate": to_float(find_col(raw, "engagement rate")),
        "replies": to_int(find_col(raw, "replies")),
        "reposts": to_int(find_col(raw, "retweets", "reposts")),
        "likes": to_int(find_col(raw, "likes", "favorites")),
        "bookmarks": to_int(find_col(raw, "bookmarks")),
        "profile_visits": to_int(find_col(raw, "user profile clicks", "profile visits")),
        "new_follows": to_int(find_col(raw, "follows", "new follows")),
        "url_clicks": to_int(find_col(raw, "url clicks", "link clicks")),
        "video_views": to_int(find_col(raw, "media views", "video views")),
        "watch_time_min": "",
        "notes": "",
    }


def normalize_yt_row(raw: dict) -> dict:
    title = find_col(raw, "Video title", "Title", "Content")
    permalink = find_col(raw, "Video", "Content URL", "URL")
    time_str = find_col(raw, "Video publish time", "Date", "Published")
    return {
        "date": time_str,
        "platform": "youtube",
        "post_url": permalink or f"yt_title:{title[:60]}",
        "text": (title or "").strip()[:280],
        "pillar": detect_pillar(title),
        "format": "video",
        "hook_type": detect_hook(title),
        "length_chars": len(title or ""),
        "impressions": to_int(find_col(raw, "Impressions")),
        "engagements": to_int(find_col(raw, "Likes")) + to_int(find_col(raw, "Comments")) + to_int(find_col(raw, "Shares")),
        "engagement_rate": to_float(find_col(raw, "Impressions click-through rate (%)", "CTR")),
        "replies": to_int(find_col(raw, "Comments")),
        "reposts": to_int(find_col(raw, "Shares")),
        "likes": to_int(find_col(raw, "Likes")),
        "bookmarks": 0,
        "profile_visits": 0,
        "new_follows": to_int(find_col(raw, "Subscribers", "Subscribers gained")),
        "url_clicks": 0,
        "video_views": to_int(find_col(raw, "Views")),
        "watch_time_min": to_float(find_col(raw, "Watch time (hours)")) * 60,
        "notes": "",
    }


def ingest_dir(d: Path, normalize) -> list[dict]:
    rows = []
    if not d.exists():
        return rows
    for csvf in sorted(d.glob("*.csv")):
        try:
            with open(csvf, newline="", encoding="utf-8") as f:
                first = f.read(1)
                if first != "﻿":
                    f.seek(0)
                for raw in csv.DictReader(f):
                    rows.append(normalize(raw))
        except Exception as e:
            print(f"  ! skipped {csvf.name}: {e}", file=sys.stderr)
    return rows


# ---------- merge + write ----------

MANUAL_FIELDS = ("pillar", "format", "hook_type", "notes")


def load_existing() -> dict:
    if not TRACKER.exists():
        return {}
    with open(TRACKER, newline="", encoding="utf-8") as f:
        return {row["post_url"]: row for row in csv.DictReader(f) if row.get("post_url")}


def write_tracker(rows: list[dict]) -> None:
    with open(TRACKER, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=TRACKER_FIELDS)
        w.writeheader()
        for r in rows:
            row = {k: r.get(k, "") for k in TRACKER_FIELDS}
            row["score"] = score_row(row)
            w.writerow(row)


def merge(existing: dict, new_rows: list[dict]) -> list[dict]:
    merged = dict(existing)
    for r in new_rows:
        url = r.get("post_url")
        if not url:
            continue
        if url in merged:
            old = merged[url]
            for fld in MANUAL_FIELDS:
                if old.get(fld) and old[fld] != "other" and old[fld] != "story":
                    r[fld] = old[fld]
            if old.get("notes"):
                r["notes"] = old["notes"]
        merged[url] = r
    return list(merged.values())


# ---------- report ----------

def report(rows: list[dict]) -> None:
    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)
    two_weeks_ago = now - timedelta(days=14)

    parsed = []
    for r in rows:
        d = parse_date(r.get("date", ""))
        if not d:
            continue
        r["_d"] = d
        r["_score"] = to_int(r.get("score")) or score_row(r)
        r["_imp"] = to_int(r.get("impressions"))
        r["_er"] = to_float(r.get("engagement_rate"))
        r["_follows"] = to_int(r.get("new_follows"))
        parsed.append(r)

    last = [r for r in parsed if r["_d"] >= week_ago]
    prev = [r for r in parsed if two_weeks_ago <= r["_d"] < week_ago]

    out: list[str] = []
    out.append(f"# Weekly content report — {now:%Y-%m-%d}")
    out.append("")
    out.append(f"Last 7 days: **{len(last)} posts**.  Prior 7 days: {len(prev)}.")

    if last:
        avg_imp = sum(r["_imp"] for r in last) / len(last)
        med_imp = sorted(r["_imp"] for r in last)[len(last) // 2]
        out.append(f"Avg impressions/post: **{avg_imp:.0f}**.  Median: {med_imp}.")

    out.append("")
    out.append("## Top 10 by virality score")
    out.append("")
    for r in sorted(last, key=lambda x: x["_score"], reverse=True)[:10]:
        out.append(f"- **[{r['_score']}]** {r['text'][:140]}")
        out.append(f"    → {r['post_url']}  ·  pillar: `{r.get('pillar','?')}`  ·  hook: `{r.get('hook_type','?')}`")

    out.append("")
    out.append("## Top 10 by engagement rate (≥500 impressions)")
    out.append("")
    er_top = sorted([r for r in last if r["_imp"] >= 500], key=lambda x: x["_er"], reverse=True)[:10]
    for r in er_top:
        out.append(f"- **[{r['_er']:.1%}]** {r['text'][:140]}")
        out.append(f"    → {r['post_url']}")

    out.append("")
    out.append("## Top 10 by new follows")
    out.append("")
    for r in sorted(last, key=lambda x: x["_follows"], reverse=True)[:10]:
        if r["_follows"] == 0:
            break
        out.append(f"- **[{r['_follows']} follows]** {r['text'][:140]}")
        out.append(f"    → {r['post_url']}")

    out.append("")
    out.append("## Pillar performance (last 7 days)")
    out.append("")
    pillars: dict[str, list[dict]] = {}
    for r in last:
        pillars.setdefault(r.get("pillar", "other"), []).append(r)
    out.append("| Pillar | Posts | Avg score | Avg impressions |")
    out.append("|---|---|---|---|")
    for p, items in sorted(pillars.items(), key=lambda x: -sum(i["_score"] for i in x[1])):
        avg_s = sum(i["_score"] for i in items) / len(items)
        avg_i = sum(i["_imp"] for i in items) / len(items)
        out.append(f"| {p} | {len(items)} | {avg_s:.0f} | {avg_i:.0f} |")

    out.append("")
    out.append("## Hook performance (last 7 days)")
    out.append("")
    hooks: dict[str, list[dict]] = {}
    for r in last:
        hooks.setdefault(r.get("hook_type", "story"), []).append(r)
    out.append("| Hook | Posts | Avg score | Avg engagement rate |")
    out.append("|---|---|---|---|")
    for h, items in sorted(hooks.items(), key=lambda x: -sum(i["_score"] for i in x[1])):
        avg_s = sum(i["_score"] for i in items) / len(items)
        avg_er = sum(i["_er"] for i in items) / len(items)
        out.append(f"| {h} | {len(items)} | {avg_s:.0f} | {avg_er:.1%} |")

    if prev:
        prev_avg = sum(r["_imp"] for r in prev) / len(prev)
        cur_avg = sum(r["_imp"] for r in last) / max(len(last), 1) if last else 0
        delta = (cur_avg - prev_avg) / max(prev_avg, 1) * 100
        out.append("")
        out.append("## Week-over-week")
        out.append("")
        out.append(f"Avg impressions: {prev_avg:.0f} → {cur_avg:.0f} (**{delta:+.1f}%**)")

    out.append("")
    out.append("## Worst 10 by score (last 7 days, ≥100 impressions)")
    out.append("")
    out.append("Look for patterns to stop doing.")
    out.append("")
    worst = sorted([r for r in last if r["_imp"] >= 100], key=lambda x: x["_score"])[:10]
    for r in worst:
        out.append(f"- [{r['_score']}] {r['text'][:140]}  ·  pillar: `{r.get('pillar','?')}`")

    REPORT.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Wrote {REPORT}")


# ---------- main ----------

def main() -> None:
    X_RAW.mkdir(parents=True, exist_ok=True)
    YT_RAW.mkdir(parents=True, exist_ok=True)

    existing = load_existing()
    new_x = ingest_dir(X_RAW, normalize_x_row)
    new_yt = ingest_dir(YT_RAW, normalize_yt_row)

    rows = merge(existing, new_x + new_yt)
    write_tracker(rows)
    print(f"Tracker: {len(rows)} total rows. Ingested {len(new_x)} X + {len(new_yt)} YT.")

    report(rows)


if __name__ == "__main__":
    main()
