#!/usr/bin/env bash
# Publish content_schedule.ics to a public GitHub Gist for iPhone subscription.
# First run: creates the gist, saves its ID locally, prints the subscribe URL.
# Later runs: updates the existing gist (same URL stays valid).
#
# Requires: gh CLI authenticated (`gh auth status`).

set -euo pipefail
cd "$(dirname "$0")"

ICS="content_schedule.ics"
ID_FILE=".gist_id"

if ! command -v gh >/dev/null 2>&1; then
  echo "Error: gh CLI not found. Install with: brew install gh"
  echo "Then: gh auth login"
  exit 1
fi

if ! gh auth status >/dev/null 2>&1; then
  echo "Error: gh not authenticated. Run: gh auth login"
  exit 1
fi

if [[ ! -f "$ICS" ]]; then
  echo "No $ICS yet — generating with default 4 weeks from today."
  python3 build_calendar.py
fi

USERNAME=$(gh api user --jq .login)

if [[ -f "$ID_FILE" ]]; then
  GIST_ID=$(cat "$ID_FILE")
  echo "Updating existing gist: $GIST_ID"
  gh gist edit "$GIST_ID" "$ICS"
else
  echo "Creating new public gist..."
  GIST_URL=$(gh gist create --public --desc "Content schedule (auto-generated)" "$ICS")
  GIST_ID="${GIST_URL##*/}"
  echo "$GIST_ID" > "$ID_FILE"
  echo "Created: $GIST_URL"
fi

RAW_URL="https://gist.githubusercontent.com/${USERNAME}/${GIST_ID}/raw/${ICS}"

echo
echo "==============================================================="
echo "Subscribe URL (paste this into iOS Calendar):"
echo
echo "  ${RAW_URL}"
echo
echo "On iPhone:"
echo "  Settings → Calendar → Accounts → Add Account → Other"
echo "  → Add Subscribed Calendar → paste the URL above → Next → Save"
echo
echo "iOS refreshes subscribed calendars roughly daily."
echo "Re-run this script anytime to push updates."
echo "==============================================================="
