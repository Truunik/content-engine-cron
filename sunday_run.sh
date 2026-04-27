#!/usr/bin/env bash
# Sunday weekly run: pull trending stories, regenerate ICS for next week,
# publish to Gist. iPhone refreshes within ~12h.
#
# Requires: ANTHROPIC_API_KEY in env, gh CLI authenticated, anthropic SDK
# installed (pip install -r requirements.txt).

set -euo pipefail
cd "$(dirname "$0")"

# Preflight: required configs must exist. Tell the user how to fix it.
missing=()
for f in profile.json schedule.json; do
  [[ -f "$f" ]] || missing+=("$f")
done
if (( ${#missing[@]} > 0 )); then
  echo "Error: missing required config file(s): ${missing[*]}"
  echo "Run: bash setup.sh   (copies *.example.* to live names)"
  exit 1
fi

# Activate the venv if it exists (created by setup.sh)
if [[ -f .venv/bin/activate ]]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi

# Load .env if present (shell-style: KEY=value)
if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

if [[ -z "${ANTHROPIC_API_KEY:-}" ]]; then
  echo "Error: ANTHROPIC_API_KEY not set."
  echo "Add to your shell rc, or copy .env.example to .env and fill it in."
  exit 1
fi

# Compute next Monday (strict — never today, even if today is Monday)
NEXT_MONDAY=$(python3 -c "
import datetime
t = datetime.date.today()
delta = (0 - t.weekday()) % 7 or 7
print(t + datetime.timedelta(days=delta))
")

echo "==> Planning week of $NEXT_MONDAY"
python3 weekly_planner.py --start "$NEXT_MONDAY"

echo
echo "==> Regenerating content_schedule.ics (1 week)"
python3 build_calendar.py --start "$NEXT_MONDAY" --weeks 1

echo
echo "==> Publishing to Gist"
bash publish.sh

echo
echo "Done. iPhone calendar will refresh within ~12 hours."
