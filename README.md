# Ticket Scraper — Daily ITA Matrix Flight Price Tracker

Track airplane ticket prices daily straight from **ITA Matrix** (`matrix.itasoftware.com`), visualize historical trends on a **GitHub Pages** dashboard, and back up daily scraping with a **Raspberry Pi fallback script** that pushes updates to GitHub.

## How It Works

```text
  Pasted ITA Matrix URL
       │
       ▼  (extracts raw_search, strips ephemeral session/solution IDs)
  data/routes.json (+ durable Google Flights link)
       │
       ├──► GitHub Actions (daily 06:17 UTC) ──► Direct Alkali API
       │                                         (POST content-alkalimatrix-pa.googleapis.com/batch,
       │                                          auto-fetches public browser API key)
       │
       ├──► Raspberry Pi fallback (09:30 UTC) ────────┤
       │     (runs --only-if-missing-today)           ▼
       │                                    data/prices/<id>.json
       │                                    data/status.json
       │                                              │
       └──────────────────────────────────────────────▼
                                     GitHub Pages Static Dashboard
                                     (web/ + data/ via Chart.js)
```

- **Zero dependencies**: Pure Python 3.10+ standard library only. No Chromium, Playwright, or `pip install` required on GitHub Actions or Raspberry Pi.
- **No manual API key required**: `scraper/alkali.py` automatically discovers Matrix's public browser API key from `matrix.itasoftware.com/search` JS bundles and caches it locally (7-day TTL). Optional override: set `ITAMATRIX_API_KEY`.
- **Zero-build frontend** (`web/`): Plain HTML/CSS/JS + Chart.js CDN. No Node.js build step required.
- **Durable links**: Because ITA Matrix `/flights?search=` and `/itinerary?search=` links expire with their server session, each route stores a permanent **Google Flights** deep link (`google_flights_url`) alongside bare `matrix.itasoftware.com/search`.
- **Pre-seeded route**: `RMQ → TFU (2027-03-31)` (`rmq-tfu-2027-03-31`).

---

## Quick Start (GitHub + GitHub Pages)

1. **Push to GitHub** (`main` branch).
2. **Enable GitHub Pages**:
   - Go to **Settings → Pages → Build and deployment → Source** and select **GitHub Actions**.
3. **Run the first scrape** (optional, otherwise runs daily at `06:17 UTC`):
   - Go to **Actions → Daily Ticket Price Scrape → Run workflow**.
   - When finished, it automatically commits `data/` and deploys the dashboard to `https://<your-username>.github.io/<repo>/`.
4. **Ensure Actions can push commits**:
   - Under **Settings → Actions → General → Workflow permissions**, ensure workflows have read and write permissions (the workflow files also declare explicit `permissions:`).

---

## Adding New Routes via ITA Matrix

Paste **any** ITA Matrix URL (`/itinerary?search=...`, `/flights?search=...`, `/calendar?search=...`, or `/search?search=...`). The tracker decodes the Base64 JSON, strips the temporary `solution` session object, stores all slices/dates/stops/routing codes/cabin/passenger options in `raw_search`, and generates a durable Google Flights link.

You can add routes in four ways:

1. **From the Web Dashboard (`+ Add Route`)**:
   - Paste the ITA Matrix URL to preview the decoded route immediately.
   - Click **Open Workflow**, **Create Issue**, or **Copy CLI**.
2. **Via GitHub Actions UI**:
   - Open **Actions → Add Route → Run workflow**, paste the URL, optionally enter a display name, and click **Run workflow**.
3. **Via GitHub Issue**:
   - Create an issue with the label `add-route` and paste the ITA Matrix URL in the body. (Restricted to `OWNER`, `COLLABORATOR`, or `MEMBER` for security.)
4. **Via CLI (local or Raspberry Pi)**:
   ```bash
   python -m scraper add "https://matrix.itasoftware.com/itinerary?search=..." --name "Optional Name"
   python -m scraper list
   git add data/ && git commit -m "feat: add route" && git push
   ```

Other useful CLI commands:

```bash
python -m scraper list
python -m scraper toggle <route_id> --disable
python -m scraper toggle <route_id> --enable
python -m scraper remove <route_id>
python -m scraper remove <route_id> --delete-history
```

---

## Preview and Run Locally

Serve the dashboard locally:

```bash
python -m scraper serve --port 8000
```

Run a live scrape locally (zero installs needed):

```bash
python -m scraper run --source local
```

Optional environment variable to override automatic API key discovery:

```bash
ITAMATRIX_API_KEY="AIza..." python -m scraper run --source local
```

---

## Raspberry Pi Fallback Setup

Cloud runners are occasionally rate-limited by Google. The Raspberry Pi fallback pulls the latest data from GitHub, skips any route that already succeeded today (`--only-if-missing-today`), scrapes missing routes using Python stdlib only, and pushes updated JSON back to GitHub (which automatically triggers a GitHub Pages redeploy).

1. **Clone the repo on your Raspberry Pi** (SSH recommended for passwordless pushes):
   ```bash
   git clone git@github.com:<your-username>/ticket_scraper.git ~/ticket_scraper
   cd ~/ticket_scraper
   ```
2. **Run the setup helper**:
   ```bash
   chmod +x scripts/rpi_setup.sh scripts/rpi_scrape.sh
   ./scripts/rpi_setup.sh
   ```
3. **Test it manually**:
   ```bash
   ./scripts/rpi_scrape.sh --force
   ```
4. **Enable the daily systemd timer** (runs at `09:30 UTC` with random jitter, ~3 hours after GitHub Actions):
   ```bash
   sudo cp scripts/ticket-scraper.service /etc/systemd/system/
   sudo cp scripts/ticket-scraper.timer /etc/systemd/system/
   # Adjust User= and WorkingDirectory= if your user is not 'pi'
   sudo nano /etc/systemd/system/ticket-scraper.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now ticket-scraper.timer
   systemctl list-timers ticket-scraper.timer
   ```

Check logs anytime with:

```bash
journalctl -u ticket-scraper.service -n 50
```

---

## Running Tests

Tests use the Python standard library (`unittest`) and require no extra installs:

```bash
python -m unittest discover -s tests -v
```

## Notes & Limitations

- **Anti-bot / rate-limit handling**: If ITA Matrix returns HTTP 403/429 or a verification challenge, the scraper intentionally stops for that route and marks it `blocked` in `data/status.json` instead of attempting to bypass it.
- **Currency**: Prices are recorded in the currency ITA Matrix returns (or specified in your search URL's `options.currency`).
- **Agent Instructions**: Includes both [`AGENTS.md`](AGENTS.md) (Antigravity) and [`.github/copilot-instructions.md`](.github/copilot-instructions.md) (GitHub Copilot).
