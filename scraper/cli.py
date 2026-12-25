"""Command-line interface for managing and scraping ITA Matrix routes."""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import random
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .alkali import (
    ScrapeApiError,
    ScrapeBlockedError,
    ScrapeTimeoutError,
    scrape_route,
)
from .itamatrix import InvalidItaMatrixUrlError, is_route_expired, parse_itamatrix_url
from .storage import (
    DEFAULT_DATA_DIR,
    has_successful_scrape_today,
    load_price_history,
    load_routes,
    prices_path,
    record_price_entry,
    save_price_history,
    save_routes,
    update_status,
)


def _emit_gh_warning(message: str) -> None:
    if os.environ.get("GITHUB_ACTIONS", "").lower() == "true":
        print(f"::warning::{message}")


def _unique_route_id(existing_ids: set[str], base_id: str) -> str:
    if base_id not in existing_ids:
        return base_id
    counter = 2
    while f"{base_id}-{counter}" in existing_ids:
        counter += 1
    return f"{base_id}-{counter}"


def _cmd_add(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    try:
        parsed = parse_itamatrix_url(args.url)
    except InvalidItaMatrixUrlError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    routes_doc = load_routes(data_dir)
    routes: list[dict[str, Any]] = routes_doc["routes"]

    # Deduplicate if an identical cleaned raw_search payload is already tracked.
    canonical_new = json.dumps(parsed.raw_search, sort_keys=True, separators=(",", ":"))
    for existing in routes:
        existing_raw = existing.get("raw_search")
        if isinstance(existing_raw, dict):
            canonical_existing = json.dumps(existing_raw, sort_keys=True, separators=(",", ":"))
            if canonical_existing == canonical_new:
                updated = False
                if args.name and existing.get("name") != args.name:
                    existing["name"] = args.name
                    updated = True
                if args.notes is not None and existing.get("notes") != args.notes:
                    existing["notes"] = args.notes
                    updated = True
                if existing.get("search_url") != parsed.search_url:
                    existing["search_url"] = parsed.search_url
                    updated = True
                if parsed.google_flights_url and existing.get("google_flights_url") != parsed.google_flights_url:
                    existing["google_flights_url"] = parsed.google_flights_url
                    updated = True
                if not existing.get("enabled", True):
                    existing["enabled"] = True
                    updated = True
                if updated:
                    save_routes(data_dir, routes_doc)
                    print(f"Updated existing route '{existing['id']}' ({existing['name']}).")
                else:
                    print(f"Route '{existing['id']}' already exists with this exact search.")
                return 0

    existing_ids = {str(r.get("id")) for r in routes}
    if args.id:
        route_id = args.id.strip().lower()
        if route_id in existing_ids:
            print(f"Error: route ID '{route_id}' already exists.", file=sys.stderr)
            return 1
    else:
        route_id = _unique_route_id(existing_ids, parsed.default_id)

    record = parsed.to_route_record(
        route_id=route_id,
        name=args.name,
        notes=args.notes or "",
    )
    routes.append(record)
    save_routes(data_dir, routes_doc)

    # Ensure history file exists so the web dashboard can always load it cleanly.
    history_file = prices_path(data_dir, route_id)
    if not history_file.is_file():
        save_price_history(
            data_dir,
            route_id,
            {
                "route_id": route_id,
                "currency": parsed.currency,
                "entries": [],
            },
        )

    print(f"Added route: {record['id']} — {record['name']}")
    print(f"  Trip:    {record['trip_type']} | Cabin: {record['cabin']} | Adults: {record['adults']}")
    print(f"  Flights: {record['google_flights_url']}")
    if parsed.had_solution:
        print("  Note:    Stripped ephemeral 'solution' session IDs.")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    routes = load_routes(data_dir)["routes"]
    if not routes:
        print("No routes configured yet. Use 'python -m scraper add <itamatrix_url>'.")
        return 0

    print(f"{'ID':<26} {'STATUS':<10} {'NAME':<28} {'LAST PRICE':<14} URL")
    print("-" * 110)
    for route in routes:
        rid = str(route.get("id", ""))
        enabled = route.get("enabled", True)
        status_label = "enabled" if enabled else "disabled"
        if is_route_expired(route):
            status_label = "expired"
        name = str(route.get("name", ""))
        history = load_price_history(data_dir, rid)
        ok_entries = [e for e in history.get("entries", []) if e.get("status") == "ok"]
        last_price = ok_entries[-1].get("display_total") if ok_entries else "—"
        url = str(route.get("google_flights_url") or route.get("search_url", ""))
        short_url = url if len(url) <= 46 else url[:43] + "..."
        print(f"{rid:<26} {status_label:<10} {name:<28} {str(last_price):<14} {short_url}")
    return 0


def _cmd_remove(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    routes_doc = load_routes(data_dir)
    before = len(routes_doc["routes"])
    routes_doc["routes"] = [r for r in routes_doc["routes"] if r.get("id") != args.route_id]
    if len(routes_doc["routes"]) == before:
        print(f"Error: route '{args.route_id}' not found.", file=sys.stderr)
        return 1

    save_routes(data_dir, routes_doc)
    if args.delete_history:
        hp = prices_path(data_dir, args.route_id)
        if hp.is_file():
            hp.unlink()
        print(f"Removed route '{args.route_id}' and deleted its price history.")
    else:
        print(f"Removed route '{args.route_id}' (price history kept).")
    return 0


def _cmd_toggle(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    routes_doc = load_routes(data_dir)
    for route in routes_doc["routes"]:
        if route.get("id") == args.route_id:
            route["enabled"] = bool(args.enable)
            save_routes(data_dir, routes_doc)
            state = "enabled" if route["enabled"] else "disabled"
            print(f"Route '{args.route_id}' is now {state}.")
            return 0
    print(f"Error: route '{args.route_id}' not found.", file=sys.stderr)
    return 1


def _cmd_run(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    routes = load_routes(data_dir)["routes"]
    now = datetime.now(timezone.utc)
    today_str = now.date().isoformat()
    run_at = now.isoformat(timespec="seconds")

    if args.route:
        targets = [r for r in routes if r.get("id") == args.route]
        if not targets:
            print(f"Error: route '{args.route}' not found.", file=sys.stderr)
            return 1
    else:
        targets = [r for r in routes if r.get("enabled", True)]

    if not targets:
        print("No enabled routes to scrape.")
        return 0

    debug_dir = Path(args.debug_dir) if args.debug_dir else None
    results: list[dict[str, Any]] = []
    attempted_any = False
    had_failure = False

    for idx, route in enumerate(targets):
        route_id = str(route.get("id"))
        if not args.include_expired and is_route_expired(route, now.date()):
            print(f"[skip] {route_id}: route dates are in the past.")
            results.append({"route_id": route_id, "status": "skipped", "reason": "expired"})
            continue

        if args.only_if_missing_today and not args.force:
            if has_successful_scrape_today(data_dir, route_id, today_str):
                print(f"[skip] {route_id}: already scraped successfully today ({today_str}).")
                results.append({"route_id": route_id, "status": "skipped", "reason": "already_ok_today"})
                continue

        if attempted_any and args.delay > 0:
            jitter = random.uniform(0.0, min(3.0, args.delay * 0.4))
            time.sleep(args.delay + jitter)
        attempted_any = True

        print(f"[scrape] {route_id} ({route.get('name')}) via {args.source}...")
        try:
            scraped = scrape_route(
                route,
                timeout_s=float(args.timeout),
                debug_dir=debug_dir,
            )
            entry: dict[str, Any] = {
                "date": today_str,
                "scraped_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "source": args.source,
                **scraped,
            }
            updated = record_price_entry(data_dir, route_id, entry, force=args.force)
            status = scraped.get("status", "ok")
            if status == "ok":
                suffix = "" if updated else " (kept existing ok entry for today)"
                print(
                    f"  [ok] {scraped.get('display_total')} "
                    f"({scraped.get('solution_count')} options, {scraped.get('capture_method')}){suffix}"
                )
            else:
                print(f"  [{status}] No matching flights found.")
            results.append(
                {
                    "route_id": route_id,
                    "status": status,
                    "min_price": scraped.get("min_price"),
                    "currency": scraped.get("currency"),
                    "display_total": scraped.get("display_total"),
                    "capture_method": scraped.get("capture_method"),
                    "error": None,
                }
            )
        except ScrapeBlockedError as exc:
            had_failure = True
            msg = str(exc)
            print(f"  [blocked] {msg}", file=sys.stderr)
            _emit_gh_warning(f"Route {route_id} blocked: {msg}")
            results.append({"route_id": route_id, "status": "blocked", "error": msg})
        except (ScrapeTimeoutError, ScrapeApiError, Exception) as exc:
            had_failure = True
            msg = str(exc)
            print(f"  [error] {msg}", file=sys.stderr)
            _emit_gh_warning(f"Route {route_id} failed: {msg}")
            results.append({"route_id": route_id, "status": "error", "error": msg})

    status_doc = update_status(data_dir, args.source, results, run_at)
    s = status_doc["summary"]
    print(
        f"Done ({args.source}): ok={s['ok']} no_flights={s['no_flights']} "
        f"blocked={s['blocked']} error={s['error']} skipped={s['skipped']}"
    )

    if args.strict and had_failure:
        return 1
    return 0


def build_site(web_dir: Path, data_dir: Path, output_dir: Path) -> None:
    if not web_dir.is_dir():
        raise FileNotFoundError(f"Web directory not found: {web_dir}")

    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    shutil.copytree(web_dir, output_dir, dirs_exist_ok=True)
    if data_dir.is_dir():
        shutil.copytree(data_dir, output_dir / "data", dirs_exist_ok=True)
    else:
        (output_dir / "data").mkdir(parents=True, exist_ok=True)


def _cmd_build_site(args: argparse.Namespace) -> int:
    web_dir = Path(args.web_dir)
    data_dir = Path(args.data_dir)
    output_dir = Path(args.output)
    try:
        build_site(web_dir, data_dir, output_dir)
    except Exception as exc:
        print(f"Error building site: {exc}", file=sys.stderr)
        return 1
    print(f"Built static site in {output_dir}")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    web_dir = Path(args.web_dir)
    data_dir = Path(args.data_dir)
    output_dir = Path(args.output)
    build_site(web_dir, data_dir, output_dir)

    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler,
        directory=str(output_dir),
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print(f"Serving {output_dir} at http://127.0.0.1:{args.port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scraper",
        description="Daily ITA Matrix airplane ticket price tracker.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", help="Add or update a route from an ITA Matrix URL.")
    p_add.add_argument("url", help="Full ITA Matrix URL containing ?search=...")
    p_add.add_argument("--name", help="Optional custom display name.")
    p_add.add_argument("--id", help="Optional custom route ID slug.")
    p_add.add_argument("--notes", default=None, help="Optional notes about the route.")
    p_add.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    p_add.set_defaults(func=_cmd_add)

    p_list = sub.add_parser("list", help="List tracked routes.")
    p_list.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    p_list.set_defaults(func=_cmd_list)

    p_remove = sub.add_parser("remove", help="Remove a route from data/routes.json.")
    p_remove.add_argument("route_id", help="Route ID to remove.")
    p_remove.add_argument("--delete-history", action="store_true", help="Also delete price history JSON.")
    p_remove.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    p_remove.set_defaults(func=_cmd_remove)

    p_toggle = sub.add_parser("toggle", help="Enable or disable a route.")
    p_toggle.add_argument("route_id", help="Route ID to update.")
    group = p_toggle.add_mutually_exclusive_group(required=True)
    group.add_argument("--enable", action="store_true")
    group.add_argument("--disable", action="store_true")
    p_toggle.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    p_toggle.set_defaults(func=_cmd_toggle)

    p_run = sub.add_parser("run", help="Scrape enabled routes and update data JSON.")
    p_run.add_argument(
        "--source",
        choices=("local", "github-actions", "raspberry-pi"),
        default="local",
        help="Tag stored with each scrape entry.",
    )
    p_run.add_argument("--route", help="Scrape only the specified route ID.")
    p_run.add_argument(
        "--only-if-missing-today",
        action="store_true",
        help="Skip routes that already have an 'ok' scrape for today (UTC).",
    )
    p_run.add_argument("--force", action="store_true", help="Overwrite today's existing 'ok' entry.")
    p_run.add_argument("--include-expired", action="store_true", help="Also scrape routes with past dates.")
    p_run.add_argument("--delay", type=float, default=5.0, help="Seconds between route scrapes.")
    p_run.add_argument("--timeout", type=float, default=60.0, help="Timeout per route in seconds.")
    p_run.add_argument("--debug-dir", default=None, help="Save raw API responses on block, error, or timeout.")
    p_run.add_argument("--strict", action="store_true", help="Exit non-zero if any route fails or is blocked.")
    p_run.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    p_run.set_defaults(func=_cmd_run)

    p_build = sub.add_parser("build-site", help="Assemble the static GitHub Pages site.")
    p_build.add_argument("--web-dir", default="web")
    p_build.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    p_build.add_argument("--output", default="_site")
    p_build.set_defaults(func=_cmd_build_site)

    p_serve = sub.add_parser("serve", help="Build and serve the dashboard locally.")
    p_serve.add_argument("--web-dir", default="web")
    p_serve.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    p_serve.add_argument("--output", default="_site")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.set_defaults(func=_cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
