---
description: Workspace rules and architecture guide for the ITA Matrix daily ticket price tracker repository.
---

# Ticket Scraper — Agent Instructions

This repository tracks airplane ticket prices daily from ITA Matrix (`matrix.itasoftware.com`), stores price history as JSON in Git, publishes a static dashboard to GitHub Pages, and includes a Raspberry Pi fallback scraper.

## Architecture & Key Paths

- `scraper/` — Python 3.10+ package using **standard library only** (zero pip or browser dependencies).
  - `scraper/itamatrix.py` — Decodes any pasted ITA Matrix URL (`/itinerary`, `/flights`, `/calendar`, `/search`), strips the ephemeral `"solution"` object (`sessionId`, `solutionSetId`, `solutionSelection`), preserves all search criteria verbatim in `raw_search`, and generates a durable `google_flights_url`.
  - `scraper/alkali.py` — Direct HTTP client for ITA Matrix's public Alkali batch API (`POST https://content-alkalimatrix-pa.googleapis.com/batch`). Resolves the public browser API key automatically from `matrix.itasoftware.com/search` JS bundles (or optional `ITAMATRIX_API_KEY` env var) and submits `/v1/search` in a `multipart/mixed` envelope. **Never include `internalUser` in `inputs`** (Alkali rejects it with HTTP 400).
  - `scraper/parser.py` — Parses `content-alkalimatrix-pa.googleapis.com` responses (plain JSON and `multipart/mixed` Google Batch envelopes), normalizes `solutionList.solutions` (handling `sl["flights"]` + slice-level `duration`), parses formatted prices/currencies, falls back to DOM row text parsing, and detects CAPTCHA / unusual-traffic walls.
  - `scraper/storage.py` — Atomic JSON read/write (`os.replace`) for `data/routes.json`, `data/prices/<route_id>.json`, and `data/status.json`.
  - `scraper/cli.py` & `scraper/__main__.py` — CLI entrypoints (`add`, `list`, `remove`, `toggle`, `run`, `build-site`, `serve`).
- `data/` — Committed JSON state:
  - `data/routes.json` — Tracked routes registry (`{ "version": 1, "routes": [...] }`).
  - `data/prices/<route_id>.json` — Daily price history per route (`{ "route_id": ..., "currency": ..., "entries": [...] }`).
  - `data/status.json` — Latest scrape run metadata and per-route status summary.
- `web/` — Zero-build static dashboard (`index.html`, `styles.css`, `app.js`) using Chart.js via CDN. No Node.js build step.
- `.github/workflows/` — All workflows use Node.js 24-compatible major action versions (`@v6`/`@v5`/`@v7`/`@v8`):
  - `deploy-pages.yml` — Reusable + push-triggered GitHub Pages builder/deployer.
  - `scrape.yml` — Daily scheduled direct-API scraper; commits `data/`, uploads debug artifacts on failure, and invokes `deploy-pages.yml` via `workflow_call` (required because `GITHUB_TOKEN` pushes do not trigger `on: push` workflows).
  - `add-route.yml` — Adds a route via `workflow_dispatch` or authorized `add-route` GitHub Issue (`OWNER`/`COLLABORATOR`/`MEMBER` only).
- `scripts/` — Raspberry Pi fallback (`rpi_scrape.sh`, `rpi_setup.sh`, `ticket-scraper.service`, `ticket-scraper.timer`). Keep LF line endings (enforced by `.gitattributes`).
- `tests/` — Standard library `unittest` suite.

## Data Schema Rules

- Always write JSON via `scraper/storage.py` atomic helpers with `indent=2`, UTF-8 encoding, and a trailing newline.
- `data/routes.json` route objects must preserve `raw_search` (minus `"solution"`), `search_url` (`https://matrix.itasoftware.com/search`), `google_flights_url`, normalized `slices`, `trip_type`, `cabin`, `adults`, `stops`, `extra_stops`, and `enabled`.
- Deduplicate added routes by canonical `raw_search` JSON (not `search_url`).
- Price history entries in `data/prices/<route_id>.json` are keyed logically by UTC `date` (`YYYY-MM-DD`). If today already has an `"ok"` entry, do not overwrite it unless `--force` is passed. Failed/blocked entries may be replaced by a later `"ok"` run (e.g., from the Raspberry Pi fallback).

## Critical Constraints

- **Never bypass CAPTCHAs, bot challenges, or access controls.** If `detect_block_or_captcha` matches or HTTP 403/429 occurs, raise `ScrapeBlockedError`, record `status: "blocked"` in `data/status.json`, do not retry the blocked request, and rely on the Raspberry Pi fallback or a later run.
- **Security in GitHub Actions:** Never interpolate untrusted inputs (like `${{ github.event.issue.body }}`) directly into shell commands. Pass them through `env:` variables.
- **Zero external runtime dependencies.** Keep `scraper/` and `tests/` pure Python 3.10+ stdlib.
- **Keep `web/` zero-build.** Mirror ITA Matrix URL decoding logic in `web/app.js` whenever `scraper/itamatrix.py` changes.
- **Keep Linux scripts LF-terminated.**

## Verification Commands

Run these before finishing changes:

```bash
python -m unittest discover -s tests -v
python -m scraper list
python -m scraper build-site --output _site
```

Remove `_site/` after verifying locally if you do not need it (it is gitignored).
