#!/usr/bin/env bash
set -euo pipefail

# Raspberry Pi fallback scraper for ITA Matrix ticket prices.
# Pulls latest repo state, scrapes any routes missing a successful run today
# (or passes extra flags like --force / --route <id>), commits, and pushes.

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

# Activate virtual environment if present.
if [[ -f "$REPO_DIR/.venv/bin/activate" ]]; then
  # shellcheck disable=SC1091
  source "$REPO_DIR/.venv/bin/activate"
fi

# Auto-detect system Chromium on Raspberry Pi OS / ARM Linux if not explicitly set.
if [[ -z "${SCRAPER_BROWSER_EXECUTABLE:-}" ]]; then
  for candidate in /usr/bin/chromium /usr/bin/chromium-browser /usr/bin/google-chrome; do
    if [[ -x "$candidate" ]]; then
      export SCRAPER_BROWSER_EXECUTABLE="$candidate"
      break
    fi
  done
fi

if [[ -n "${SCRAPER_BROWSER_EXECUTABLE:-}" ]]; then
  echo "Using browser executable: $SCRAPER_BROWSER_EXECUTABLE"
fi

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
