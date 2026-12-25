# GitHub Copilot Instructions — Ticket Scraper

Daily ITA Matrix (`matrix.itasoftware.com`) airplane ticket price tracker using ITA Matrix's public Alkali API directly, a zero-build GitHub Pages dashboard, and a Raspberry Pi fallback scraper.

## Repository Layout

- `scraper/` — Python 3.10+ package, **stdlib only** (zero pip or browser dependencies).
  - `itamatrix.py`: Parse any pasted ITA Matrix URL, handle URL-encoded/unpadded/URL-safe Base64 JSON, strip ephemeral `"solution"` session state, store `raw_search`, and generate durable `google_flights_url`.
  - `alkali.py`: Direct HTTP client for `POST https://content-alkalimatrix-pa.googleapis.com/batch` (`/v1/search`). Auto-fetches the public browser API key from `matrix.itasoftware.com/search` JS bundles (or `ITAMATRIX_API_KEY` env var). Never send `internalUser` in `inputs`.
  - `parser.py`: Parse Google Batch `multipart/mixed` and plain JSON responses for `solutionList.solutions` (extracting slice-level `flights` and `duration`), parse currency/price strings, and detect CAPTCHA/block pages.
  - `storage.py`: Atomic JSON storage (`indent=2`, trailing newline) for `data/routes.json`, `data/prices/<route_id>.json`, and `data/status.json`.
  - `cli.py` / `__main__.py`: CLI subcommands (`add`, `list`, `remove`, `toggle`, `run`, `build-site`, `serve`).
- `data/` — Tracked routes, per-route daily price history JSON, and `status.json`.
- `web/` — Zero-build static dashboard (`index.html`, `styles.css`, `app.js`, Chart.js CDN). Keep the client-side ITA Matrix URL decoder in `web/app.js` aligned with `scraper/itamatrix.py`.
- `.github/workflows/` — Node.js 24 action versions (`@v6`/`@v5`/`@v7`/`@v8`): `scrape.yml` (daily cron + dispatch), `add-route.yml` (dispatch + authorized issue trigger), and `deploy-pages.yml` (reusable Pages deployer called via `workflow_call` because `GITHUB_TOKEN` pushes do not trigger `on: push`).
- `scripts/` — Raspberry Pi fallback (`rpi_scrape.sh`, `rpi_setup.sh`, systemd `.service`/`.timer` units). Must keep LF line endings (`.gitattributes`).
- `tests/` — `unittest` suite using stdlib only.

## Conventions & Safety Rules

- Keep core code and tests zero-dependency (Python 3.10+ stdlib only).
- Never attempt to solve or bypass CAPTCHAs/anti-bot challenges. Surface blocks/403/429 cleanly via `ScrapeBlockedError` and `status: "blocked"` so the Raspberry Pi fallback can fill gaps.
- When editing `.github/workflows/*.yml`, always pass user/issue/dispatch inputs via `env:` blocks rather than direct `${{ ... }}` shell interpolation.
- Only overwrite a same-day price entry if the previous entry was not `"ok"` or `--force` is specified.
- Deduplicate routes by canonical `raw_search` JSON, preserving options/slices/routing codes verbatim (minus `"solution"`).

## Verification

```bash
python -m unittest discover -s tests -v
python -m scraper list
python -m scraper build-site --output _site
```
