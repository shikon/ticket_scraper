"""Atomic JSON storage helpers for routes, price histories, and scrape status."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_DATA_DIR = Path("data")


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(serialized)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def routes_path(data_dir: Path) -> Path:
    return data_dir / "routes.json"


def prices_path(data_dir: Path, route_id: str) -> Path:
    return data_dir / "prices" / f"{route_id}.json"


def status_path(data_dir: Path) -> Path:
    return data_dir / "status.json"


def load_routes(data_dir: Path) -> dict[str, Any]:
    data = _read_json(routes_path(data_dir), {"version": 1, "routes": []})
    if "version" not in data:
        data["version"] = 1
    if "routes" not in data or not isinstance(data["routes"], list):
        data["routes"] = []
    return data


def save_routes(data_dir: Path, data: dict[str, Any]) -> None:
    _atomic_write_json(routes_path(data_dir), data)


def load_price_history(data_dir: Path, route_id: str) -> dict[str, Any]:
    return _read_json(
        prices_path(data_dir, route_id),
        {"route_id": route_id, "currency": None, "entries": []},
    )


def save_price_history(data_dir: Path, route_id: str, history: dict[str, Any]) -> None:
    _atomic_write_json(prices_path(data_dir, route_id), history)


def load_status(data_dir: Path) -> dict[str, Any]:
    return _read_json(
        status_path(data_dir),
        {
            "last_run_at": None,
            "last_source": None,
            "summary": {
                "total": 0,
                "ok": 0,
                "no_flights": 0,
                "blocked": 0,
                "error": 0,
                "skipped": 0,
            },
            "routes": {},
        },
    )


def save_status(data_dir: Path, status: dict[str, Any]) -> None:
    _atomic_write_json(status_path(data_dir), status)


def has_successful_scrape_today(data_dir: Path, route_id: str, today_str: str) -> bool:
    history = load_price_history(data_dir, route_id)
    for entry in history.get("entries", []):
        if entry.get("date") == today_str and entry.get("status") == "ok":
            return True
    return False


def record_price_entry(
    data_dir: Path,
    route_id: str,
    entry: dict[str, Any],
    *,
    force: bool = False,
) -> bool:
    """Append or replace a daily price entry. Returns True if history was updated."""
    history = load_price_history(data_dir, route_id)
    entries: list[dict[str, Any]] = history.get("entries", [])
    target_date = entry.get("date")

    existing_idx = next(
        (i for i, item in enumerate(entries) if item.get("date") == target_date),
        None,
    )

    if existing_idx is not None:
        existing = entries[existing_idx]
        if existing.get("status") == "ok" and not force:
            return False
        entries[existing_idx] = entry
    else:
        entries.append(entry)

    entries.sort(key=lambda item: str(item.get("date") or ""))
    history["route_id"] = route_id
    history["entries"] = entries

    if entry.get("currency"):
        history["currency"] = entry["currency"]

    save_price_history(data_dir, route_id, history)
    return True


def update_status(
    data_dir: Path,
    source: str,
    results: list[dict[str, Any]],
    run_at: str,
) -> dict[str, Any]:
    """Update data/status.json with the latest run summary and per-route status."""
    status = load_status(data_dir)
    route_statuses = status.get("routes")
    if not isinstance(route_statuses, dict):
        route_statuses = {}

    summary = {
        "total": len(results),
        "ok": 0,
        "no_flights": 0,
        "blocked": 0,
        "error": 0,
        "skipped": 0,
    }

    for res in results:
        res_status = str(res.get("status") or "error")
        if res_status in summary:
            summary[res_status] += 1
        else:
            summary["error"] += 1

        route_id = res.get("route_id")
        if not route_id:
            continue

        if res_status == "skipped":
            if route_id in route_statuses:
                continue

        route_statuses[route_id] = {
            "status": res_status,
            "checked_at": run_at,
            "source": source,
            "min_price": res.get("min_price"),
            "currency": res.get("currency"),
            "display_total": res.get("display_total"),
            "error": res.get("error"),
            "capture_method": res.get("capture_method"),
        }

    status["last_run_at"] = run_at
    status["last_source"] = source
    status["summary"] = summary
    status["routes"] = route_statuses
    save_status(data_dir, status)
    return status
