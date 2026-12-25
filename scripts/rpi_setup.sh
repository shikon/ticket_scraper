#!/usr/bin/env bash
set -euo pipefail

# Helper setup script for Raspberry Pi OS.
# Pure Python 3.10+ stdlib — no Chromium, Playwright, or pip packages needed.

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "=== Ticket Scraper — Raspberry Pi Setup ==="

if ! command -v python3 >/dev/null 2>&1; then
  echo "Installing python3..."
  sudo apt-get update
  sudo apt-get install -y python3
fi

python3 -c 'import sys; assert sys.version_info >= (3, 10), f"Python 3.10+ required, got {sys.version}"'

chmod +x "$REPO_DIR/scripts/rpi_scrape.sh" "$REPO_DIR/scripts/rpi_setup.sh"

echo ""
echo "Checking configured routes:"
python3 -m scraper list

cat <<EOF

=== Next Steps ===
1. Ensure Git push works non-interactively on this Pi:
   - Recommended: add an SSH deploy key (with write access) in GitHub repo Settings -> Deploy keys,
     and clone/set remote using SSH: git@github.com:<owner>/<repo>.git
   - Configure git identity if not set:
       git config user.name "Raspberry Pi Scraper"
       git config user.email "pi@local"

2. Test a manual run:
   ./scripts/rpi_scrape.sh --force

3. Enable the daily systemd fallback timer (09:30 UTC, after GitHub Actions at 06:17 UTC):
   sudo cp scripts/ticket-scraper.service /etc/systemd/system/
   sudo cp scripts/ticket-scraper.timer /etc/systemd/system/
   # Edit User= and WorkingDirectory= in /etc/systemd/system/ticket-scraper.service if needed!
   sudo systemctl daemon-reload
   sudo systemctl enable --now ticket-scraper.timer
   systemctl list-timers ticket-scraper.timer
EOF
