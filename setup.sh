#!/usr/bin/env bash
# Bootstrap a fresh content-engine-cron clone.
# Idempotent: safe to re-run; never overwrites an existing user file.
#
# What it does:
#   1. Copies each *.example.* to its real name if missing
#   2. Creates a Python venv at .venv if one doesn't exist
#   3. Installs requirements.txt into the venv
#   4. Prints the next steps

set -euo pipefail
cd "$(dirname "$0")"

copy_if_missing() {
  local src="$1"
  local dst="$2"
  if [[ -f "$dst" ]]; then
    echo "  ✓ $dst already exists — leaving it"
  else
    cp "$src" "$dst"
    echo "  + created $dst from $src"
  fi
}

echo "==> Copying example configs (only if missing)"
copy_if_missing .env.example                .env
copy_if_missing profile.example.json        profile.json
copy_if_missing schedule.example.json       schedule.json
copy_if_missing score_config.example.json   score_config.json
copy_if_missing templates.example.md        templates.md

echo
if [[ ! -d .venv ]]; then
  echo "==> Creating Python virtualenv at .venv"
  python3 -m venv .venv
fi
echo "==> Installing dependencies into .venv"
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --quiet -r requirements.txt
deactivate

echo
echo "================================================================"
echo "Setup done. Next steps:"
echo
echo "  1. Edit .env and add your ANTHROPIC_API_KEY"
echo "     (get one from https://console.anthropic.com/)"
echo
echo "  2. Edit profile.json    — who you are, your voice, your topics"
echo "     Edit schedule.json   — slot times + weekly themes"
echo "     (templates.md and score_config.json have sensible defaults)"
echo
echo "  3. Smoke-test (no API call, no cost):"
echo "       source .venv/bin/activate"
echo "       python3 weekly_planner.py --dry-run"
echo
echo "  4. When ready, install GitHub CLI and authenticate:"
echo "       brew install gh && gh auth login"
echo
echo "  5. Run the weekly pipeline:"
echo "       bash sunday_run.sh"
echo
echo "  6. The script prints a Gist URL — subscribe to it on iOS:"
echo "       Settings → Calendar → Accounts → Add Account → Other →"
echo "       Add Subscribed Calendar → paste URL → Save"
echo "================================================================"
