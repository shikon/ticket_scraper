# Ticket Scraper — Daily ITA Matrix Flight Price Tracker

Track airplane ticket prices daily straight from **ITA Matrix** (`matrix.itasoftware.com`), visualize historical trends on a **GitHub Pages** dashboard, and back up daily scraping with a **Raspberry Pi fallback script** that pushes updates to GitHub.

## How It Works

```text
  ITA Matrix URL
       │
       ▼  (strips ephemeral session/solution IDs)
  data/routes.json
       │
       ├──► GitHub Actions (daily 06:17 UTC) ──► Playwright Chromium
       │                                              │
       │                                   (intercepts Alkali JSON,
       │                                    DOM fallback, CAPTCHA-safe)
       │                                              │
       ├──► Raspberry Pi fallback (09:30 UTC) ────────┤
       │     (runs --only-if-missing-today)           ▼
       │                                    data/prices/<id>.json
       │                                    data/status.json
       │                                              │
       └──────────────────────────────────────────────▼
                                     GitHub Pages Static Dashboard
                                     (web/ + data/ via Chart.js)
```

- **Zero-build frontend** (`web/`): Plain HTML/CSS/JS + Chart.js CDN. No Node.js build step required.
- **Zero-dependency core CLI** (`scraper/`): Python 3.10+ stdlib only for URL decoding, route management, storage, static site builds, and tests. Only `playwright` is needed for live scraping.
- **Pre-seeded route**: `RMQ → TFU (2027-03-31)` (`rmq-tfu-2027-03-31`), cleaned from your ITA Matrix itinerary URL with session tokens removed.

---

## Quick Start (GitHub + GitHub Pages)

1. **Create a GitHub repository** (e.g., `ticket_scraper`) and push this repo:
   ```bash
   git remote add origin https://github.com/<your-username>/ticket_scraper.git
   git push -u origin main
   ```
2. **Enable GitHub Pages**:
   - Go to **Settings → Pages → Build and deployment → Source** and select **GitHub Actions**.
3. **Run the first scrape** (optional, otherwise runs daily at `06:17 UTC`):
   - Go to **Actions → Daily Ticket Price Scrape → Run workflow**.
   - When finished, it automatically commits `data/` and deploys the dashboard to `https://<your-username>.github.io/ticket_scraper/`.
4. **Ensure Actions can push commits**:
   - Under **Settings → Actions → General → Workflow permissions**, ensure workflows have read and write permissions (the workflow files also declare explicit `permissions:`).

---

## Adding New Routes via ITA Matrix

Paste **any** ITA Matrix URL (`/itinerary?search=...`, `/flights?search=...`, `/calendar?search=...`, or `/search?search=...`). The tracker automatically decodes the Base64 JSON, strips the temporary `solution` session object, and keeps all slices, dates, stops, routing codes, cabin, and passenger options intact.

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

## Preview the Dashboard Locally

```bash
python -m scraper serve --port 8000
```

Open `http://127.0.0.1:8000` in your browser. (Press `Ctrl+C` to stop.)

To run a live scrape locally (requires Playwright + Chromium):

```bash
pip install -r requirements.txt
playwright install chromium
python -m scraper run --source local
```

---

## Raspberry Pi Fallback Setup

Cloud runners (like GitHub Actions) are occasionally rate-limited or shown a CAPTCHA by ITA Matrix. The included Raspberry Pi fallback script pulls the latest data from GitHub, skips any route that already succeeded today (`--only-if-missing-today`), scrapes whatever is missing using your residential IP, and pushes the updated JSON back to GitHub (which automatically triggers a GitHub Pages redeploy).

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
   This installs/checks system Chromium (`/usr/bin/chromium` or `/usr/bin/chromium-browser`), creates `.venv`, and installs `requirements.txt`.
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

Core tests use the Python standard library (`unittest`) and require no extra installs:

```bash
python -m unittest discover -s tests -v
```

## Notes & Limitations

- **Anti-bot / CAPTCHA handling**: If ITA Matrix presents a verification challenge, the scraper intentionally stops for that route and marks it `blocked` in `data/status.json` instead of attempting to bypass it. The Raspberry Pi fallback can then try later from a home network.
- **ITA Matrix currency**: Prices are recorded in the currency ITA Matrix returns (or explicitly specified in your search URL's `options.currency`).
- **Agent Instructions**: Includes both [`AGENTS.md`](AGENTS.md) (Antigravity) and [`.github/copilot-instructions.md`](.github/copilot-instructions.md) (GitHub Copilot).
