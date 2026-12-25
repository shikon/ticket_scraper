#!/usr/bin/env bash
set -euo pipefail

# Raspberry Pi fallback scraper for ITA Matrix ticket prices.
# Uses Python 3.10+ stdlib only (no Chromium or Playwright required).

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

LOCK_FILE="/tmp/ticket-scraper.lock"
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "Another ticket-scraper run is already in progress. Exiting."
  exit 0
fi

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Starting Raspberry Pi fallback scrape..."

# Pull latest GitHub Actions updates first.
git pull --rebase --autostash

python3 -m scraper run --source raspberry-pi --only-if-missing-today "$@"

git add data/
if git diff --cached --quiet; then
  echo "No new price updates to push."
  exit 0
fi

git commit -m "chore(data): update flight prices via raspberry-pi ($(date -u +%Y-%m-%d))"
git pull --rebase --autostash
git push

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Pushed updated prices to GitHub."
