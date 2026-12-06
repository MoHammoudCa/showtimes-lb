#!/bin/bash
# Sets up the Mac fallback job (scrapes VOX from your Mac and pushes it to GitHub).
# Run once from the project folder:   bash scripts/install_mac_fallback.sh
set -euo pipefail

PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/com.showtimeslb.fallback.plist"

cd "$PROJECT"
echo "Project: $PROJECT"

if [ ! -x .venv/bin/python ]; then
  echo "Creating virtual environment..."
  python3 -m venv .venv
fi
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e .

mkdir -p .cache "$HOME/Library/LaunchAgents"
sed "s#__PROJECT__#$PROJECT#g" deploy/com.showtimeslb.fallback.plist > "$PLIST"

launchctl bootout "gui/$(id -u)/com.showtimeslb.fallback" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"

echo
echo "Installed. It runs at 07:00, 13:00, 19:00 and whenever you log in."
echo "Run it now:   .venv/bin/python -m showtimes fallback"
echo "See the log:  tail -f .cache/fallback.log"
echo "Remove it:    launchctl bootout gui/\$(id -u)/com.showtimeslb.fallback && rm \"$PLIST\""
