#!/usr/bin/env bash
set -euo pipefail

# Helper setup script for Raspberry Pi OS (Debian Bookworm/Trixie, ARM).

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "=== Ticket Scraper — Raspberry Pi Setup ==="

if ! command -v python3 >/dev/null 2>&1; then
  echo "Installing python3 and python3-venv..."
  sudo apt-get update
  sudo apt-get install -y python3 python3-venv python3-pip
fi

if [[ ! -x /usr/bin/chromium && ! -x /usr/bin/chromium-browser ]]; then
  echo "Installing system Chromium (recommended over Playwright download on ARM)..."
  sudo apt-get update
  sudo apt-get install -y chromium || sudo apt-get install -y chromium-browser
fi

if [[ ! -d "$REPO_DIR/.venv" ]]; then
  echo "Creating virtual environment in .venv..."
  python3 -m venv "$REPO_DIR/.venv"
fi

# shellcheck disable=SC1091
source "$REPO_DIR/.venv/bin/activate"
pip install --upgrade pip
pip install -r "$REPO_DIR/requirements.txt"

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
