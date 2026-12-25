"""Playwright-based headless Chromium scraper for ITA Matrix."""

from __future__ import annotations

import os
import platform
import time
from pathlib import Path
from typing import Any

from .parser import (
    detect_block_or_captcha,
    detect_no_flights_text,
    parse_alkali_response,
    parse_dom_rows,
)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class ScrapeError(RuntimeError):
    """Base error raised during live route scraping."""


class ScrapeBlockedError(ScrapeError):
    """Raised when ITA Matrix presents a CAPTCHA or unusual-traffic block."""


class ScrapeTimeoutError(ScrapeError):
    """Raised when results do not appear before timeout."""


class ScrapeDependencyError(ScrapeError):
    """Raised when optional Playwright dependency is not installed."""


def find_system_chromium() -> str | None:
    """Locate a system Chromium executable via env var or common ARM Linux paths."""
    env_exec = os.environ.get("SCRAPER_BROWSER_EXECUTABLE", "").strip()
    if env_exec and Path(env_exec).is_file():
        return env_exec

    machine = platform.machine().lower()
    if platform.system() == "Linux" and (machine.startswith("arm") or machine == "aarch64"):
        for candidate in (
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/usr/bin/google-chrome",
        ):
            if Path(candidate).is_file():
                return candidate

    return None


def _is_candidate_response(url: str) -> bool:
    lower = url.lower()
    return (
        "alkalimatrix" in lower
        or ("googleapis.com" in lower and ("batch" in lower or "search" in lower))
        or ("itasoftware.com" in lower and ("batch" in lower or "search" in lower))
    )


def _save_debug_artifacts(page: Any, debug_dir: Path | None, route_id: str) -> None:
    if debug_dir is None:
        return
    try:
        debug_dir.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(debug_dir / f"debug_{route_id}.png"), full_page=True)
        (debug_dir / f"debug_{route_id}.html").write_text(
            page.content(), encoding="utf-8"
        )
    except Exception:
        pass


def _scrape_once(
    route: dict[str, Any],
    *,
    timeout_ms: int,
    headless: bool,
    browser_executable: str | None,
    debug_dir: Path | None,
) -> dict[str, Any]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ScrapeDependencyError(
            "Playwright is not installed. Run: pip install -r requirements.txt && playwright install chromium"
        ) from exc

    route_id = str(route.get("id") or "route")
    search_url = str(route.get("search_url") or "")
    if not search_url:
        raise ScrapeError(f"Route '{route_id}' is missing 'search_url'.")

    executable = browser_executable or find_system_chromium()
    launch_args = [
        "--disable-dev-shm-usage",
        "--disable-gpu",
    ]
    if os.environ.get("CI") or (platform.system() == "Linux" and hasattr(os, "geteuid") and os.geteuid() == 0):
        launch_args.append("--no-sandbox")

    captured_payloads: list[str] = []

    with sync_playwright() as p:
        launch_kwargs: dict[str, Any] = {
            "headless": headless,
            "args": launch_args,
        }
        if executable:
            launch_kwargs["executable_path"] = executable

        browser = p.chromium.launch(**launch_kwargs)
        try:
            context = browser.new_context(
                user_agent=DEFAULT_USER_AGENT,
                viewport={"width": 1366, "height": 900},
                locale="en-US",
            )
            page = context.new_page()

            def on_response(response: Any) -> None:
                try:
                    if not _is_candidate_response(response.url):
                        return
                    if response.status >= 400:
                        return
                    content_type = (response.headers.get("content-type") or "").lower()
                    if (
                        "json" in content_type
                        or "multipart/mixed" in content_type
                        or "text/plain" in content_type
                        or "alkalimatrix" in response.url.lower()
                    ):
                        text = response.text()
                        if text and "solutionList" in text:
                            captured_payloads.append(text)
                except Exception:
                    return

            page.on("response", on_response)

            page.goto(search_url, wait_until="domcontentloaded", timeout=timeout_ms)

            deadline = time.monotonic() + (timeout_ms / 1000.0)
            dom_seen_at: float | None = None

            while time.monotonic() < deadline:
                # 1. Immediately inspect any captured Alkali responses.
                for body in list(captured_payloads):
                    parsed = parse_alkali_response(body)
                    if parsed is not None:
                        return parsed

                # 2. Check for CAPTCHA / anti-bot wall (fail cleanly, never bypass).
                try:
                    current_url = page.url
                    body_text = page.inner_text("body", timeout=2000)
                except Exception:
                    current_url = page.url
                    body_text = ""

                block_reason = detect_block_or_captcha(current_url, body_text)
                if block_reason:
                    _save_debug_artifacts(page, debug_dir, route_id)
                    raise ScrapeBlockedError(block_reason)

                # 3. Check for explicit empty results message.
                if detect_no_flights_text(body_text):
                    return {
                        "status": "no_flights",
                        "currency": None,
                        "min_price": None,
                        "display_total": None,
                        "solution_count": 0,
                        "cheapest": None,
                        "top_itineraries": [],
                        "capture_method": "dom",
                    }

                # 4. If Angular Material result rows appeared, allow a brief settle
                # window for the network payload, then fall back to DOM extraction.
                try:
                    rows = page.locator("mat-row, tr.mat-mdc-row")
                    row_count = rows.count()
                except Exception:
                    row_count = 0

                if row_count > 0:
                    if dom_seen_at is None:
                        dom_seen_at = time.monotonic()
                    elif time.monotonic() - dom_seen_at >= 3.0:
                        rows_text = [
                            rows.nth(i).inner_text(timeout=2000)
                            for i in range(min(row_count, 25))
                        ]
                        dom_parsed = parse_dom_rows(rows_text)
                        if dom_parsed is not None:
                            return dom_parsed

                time.sleep(0.5)

            # One final check of captured payloads before timing out.
            for body in list(captured_payloads):
                parsed = parse_alkali_response(body)
                if parsed is not None:
                    return parsed

            _save_debug_artifacts(page, debug_dir, route_id)
            raise ScrapeTimeoutError(
                f"Timed out after {timeout_ms // 1000}s waiting for ITA Matrix results for '{route_id}'."
            )
        finally:
            browser.close()


def scrape_route(
    route: dict[str, Any],
    timeout_ms: int = 60000,
    headless: bool = True,
    browser_executable: str | None = None,
    debug_dir: Path | None = None,
) -> dict[str, Any]:
    """Scrape a route with one retry on transient timeout, never retrying CAPTCHA blocks."""
    last_timeout: ScrapeTimeoutError | None = None

    for attempt in range(2):
        try:
            return _scrape_once(
                route,
                timeout_ms=timeout_ms,
                headless=headless,
                browser_executable=browser_executable,
                debug_dir=debug_dir,
            )
        except ScrapeBlockedError:
            raise
        except ScrapeDependencyError:
            raise
        except ScrapeTimeoutError as exc:
            last_timeout = exc
            if attempt == 0:
                time.sleep(2.0)
                continue
            raise

    assert last_timeout is not None
    raise last_timeout
