# GitHub Copilot Instructions — Ticket Scraper

Daily ITA Matrix (`matrix.itasoftware.com`) airplane ticket price tracker with GitHub Actions scraping, a zero-build GitHub Pages dashboard, and a Raspberry Pi fallback scraper.

## Repository Layout

- `scraper/` — Python 3.10+ package. **Keep core modules stdlib-only**; only `scraper/browser.py` lazy-imports `playwright`.
  - `itamatrix.py`: Parse any ITA Matrix URL, handle URL-encoded/unpadded/URL-safe Base64 JSON, strip ephemeral `"solution"` session state, and emit a durable `https://matrix.itasoftware.com/search?search=...` URL (since `/flights` and `/calendar` require an active `solution`).
  - `parser.py`: Parse Google Batch `multipart/mixed` and plain JSON responses from `content-alkalimatrix-pa.googleapis.com` for `solutionList.solutions`, parse currency/price strings, provide DOM row fallback parsing, and detect CAPTCHA/block pages.
  - `browser.py`: Playwright headless Chromium scraper (submits the pre-filled `/search` form once hydrated, network interception first, DOM fallback second, debug artifacts on failure; auto-detects system Chromium on ARM Linux).
  - `storage.py`: Atomic JSON storage (`indent=2`, trailing newline) for `data/routes.json`, `data/prices/<route_id>.json`, and `data/status.json`.
  - `cli.py` / `__main__.py`: CLI subcommands (`add`, `list`, `remove`, `toggle`, `run`, `build-site`, `serve`).
- `data/` — Tracked routes, per-route daily price history JSON, and `status.json`.
- `web/` — Zero-build static dashboard (`index.html`, `styles.css`, `app.js`, Chart.js CDN). Keep the client-side ITA Matrix URL decoder in `web/app.js` aligned with `scraper/itamatrix.py`.
- `.github/workflows/` — `scrape.yml` (daily cron + dispatch), `add-route.yml` (dispatch + authorized issue trigger), and `deploy-pages.yml` (reusable Pages deployer called via `workflow_call` because `GITHUB_TOKEN` pushes do not trigger `on: push`).
- `scripts/` — Raspberry Pi fallback (`rpi_scrape.sh`, `rpi_setup.sh`, systemd `.service`/`.timer` units). Must keep LF line endings (`.gitattributes`).
- `tests/` — `unittest` suite using stdlib only.

## Conventions & Safety Rules

- Do not add mandatory pip dependencies to core CLI/tests; `requirements.txt` contains only `playwright`.
- Never attempt to solve or bypass CAPTCHAs/anti-bot challenges. Surface blocks cleanly via `ScrapeBlockedError` and `status: "blocked"` so the Raspberry Pi fallback can fill gaps.
- When editing `.github/workflows/*.yml`, always pass user/issue/dispatch inputs via `env:` blocks rather than direct `${{ ... }}` shell interpolation.
- Only overwrite a same-day price entry if the previous entry was not `"ok"` or `--force` is specified.
- Preserve `raw_search` options/slices/routing codes verbatim when cleaning ITA Matrix URLs; only remove the top-level `"solution"` key.

## Verification

```bash
python -m unittest discover -s tests -v
python -m scraper list
python -m scraper build-site --output _site
```
