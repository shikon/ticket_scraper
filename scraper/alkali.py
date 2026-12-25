"""Direct HTTP client for ITA Matrix's public Alkali batch API (stdlib only).

Resolves Matrix's public browser API key automatically from the live
matrix.itasoftware.com JS bundle (or ITAMATRIX_API_KEY env var), wraps
/v1/search in a multipart/mixed batch envelope, and parses solutions directly.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .parser import detect_block_or_captcha, parse_alkali_response

ORIGIN = "https://matrix.itasoftware.com"
SEARCH_PAGE_URL = f"{ORIGIN}/search"
BATCH_URL = "https://content-alkalimatrix-pa.googleapis.com/batch"

API_KEY_ENV_VAR = "ITAMATRIX_API_KEY"
API_KEY_CACHE_TTL_SECONDS = 7 * 24 * 3600

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

DEFAULT_SUMMARIZERS = [
    "carrierStopMatrix",
    "currencyNotice",
    "solutionList",
    "itineraryPriceSlider",
    "itineraryCarrierList",
    "itineraryDepartureTimeRanges",
    "itineraryArrivalTimeRanges",
    "durationSliderItinerary",
    "itineraryOrigins",
    "itineraryDestinations",
    "itineraryStopCountList",
    "warningsItinerary",
]

_CABIN_WIRE = {
    "COACH": "COACH",
    "ECONOMY": "COACH",
    "PREMIUM_COACH": "PREMIUM-COACH",
    "PREMIUM-COACH": "PREMIUM-COACH",
    "PREMIUM_ECONOMY": "PREMIUM-COACH",
    "PREMIUM-ECONOMY": "PREMIUM-COACH",
    "BUSINESS": "BUSINESS",
    "FIRST": "FIRST",
}

_API_KEY_RE = re.compile(r"AIza[0-9A-Za-z_-]{35}")
_MATRIX_PROD_KEY_RE = re.compile(r'\.matrix\s*=\s*"(AIza[0-9A-Za-z_-]{35})"')
_ALKALI_SCRIPT_RE = re.compile(r'src=["\']((?:https?:)?//www\.gstatic\.com/alkali/[^"\']+\.js)["\']')
_SCRIPT_SRC_RE = re.compile(r'src=["\']([^"\']+\.js[^"\']*)["\']')

_runtime_key_cache: str | None = None


class ScrapeError(RuntimeError):
    """Base error raised during route scraping."""


class ScrapeBlockedError(ScrapeError):
    """Raised when ITA Matrix rate-limits or presents a CAPTCHA/anti-bot wall."""


class ScrapeTimeoutError(ScrapeError):
    """Raised when an Alkali API request times out."""


class ScrapeApiError(ScrapeError):
    """Raised when the Alkali API key or response payload fails."""


def _key_cache_path() -> Path:
    base = os.environ.get("ITAMATRIX_CACHE_DIR")
    cache_dir = Path(base).expanduser() if base else Path.home() / ".cache" / "ticket-scraper"
    return cache_dir / "api_key"


def _read_cached_key() -> str | None:
    path = _key_cache_path()
    if not path.is_file():
        return None
    try:
        if time.time() - path.stat().st_mtime > API_KEY_CACHE_TTL_SECONDS:
            return None
        value = path.read_text(encoding="utf-8").strip()
        return value if _API_KEY_RE.fullmatch(value) else None
    except OSError:
        return None


def _write_cached_key(key: str) -> None:
    path = _key_cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(key, encoding="utf-8")
    except OSError:
        pass


def reset_api_key_cache() -> None:
    """Clear in-process and on-disk cached API key (useful for tests or refresh)."""
    global _runtime_key_cache
    _runtime_key_cache = None
    try:
        _key_cache_path().unlink()
    except OSError:
        pass


def _extract_matrix_key_from_text(text: str) -> str | None:
    """Extract the production Matrix API key from HTML or Alkali JS bundle text."""
    prod = _MATRIX_PROD_KEY_RE.search(text)
    if prod:
        return prod.group(1)

    marker = text.find('applicationTitle:"Matrix"')
    if marker != -1:
        window = text[max(0, marker - 100) : marker + 400]
        match = _API_KEY_RE.search(window)
        if match:
            return match.group(0)

    return None


def _http_get_text(url: str, timeout: float) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _fetch_live_api_key(timeout: float = 20.0) -> str:
    html = _http_get_text(SEARCH_PAGE_URL, timeout=timeout)

    key = _extract_matrix_key_from_text(html)
    if key:
        return key

    script_urls: list[str] = []
    for match in _ALKALI_SCRIPT_RE.finditer(html):
        src = match.group(1)
        script_urls.append(f"https:{src}" if src.startswith("//") else src)

    if not script_urls:
        for match in _SCRIPT_SRC_RE.finditer(html):
            src = match.group(1)
            if "analytics" in src.lower():
                continue
            if src.startswith("//"):
                script_urls.append(f"https:{src}")
            elif src.startswith("http"):
                script_urls.append(src)
            else:
                script_urls.append(f"{ORIGIN}/{src.lstrip('/')}")

    for js_url in script_urls:
        try:
            js_text = _http_get_text(js_url, timeout=timeout)
        except Exception:
            continue
        key = _extract_matrix_key_from_text(js_text)
        if key:
            return key

    raise ScrapeApiError(
        "Could not locate Matrix public API key in matrix.itasoftware.com JS bundles. "
        f"Set {API_KEY_ENV_VAR} to override."
    )


def resolve_api_key(timeout: float = 20.0, force_refresh: bool = False) -> str:
    """Resolve the public ITA Matrix API key: env var -> cache -> live JS bundle."""
    global _runtime_key_cache

    env_val = os.environ.get(API_KEY_ENV_VAR, "").strip()
    if env_val:
        if not _API_KEY_RE.fullmatch(env_val):
            raise ScrapeApiError(f"{API_KEY_ENV_VAR} does not match expected AIza... format.")
        return env_val

    if not force_refresh:
        if _runtime_key_cache:
            return _runtime_key_cache
        cached = _read_cached_key()
        if cached:
            _runtime_key_cache = cached
            return cached

    key = _fetch_live_api_key(timeout=timeout)
    _runtime_key_cache = key
    _write_cached_key(key)
    return key


def _parse_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lower = value.strip().lower()
        if lower in {"true", "1", "yes"}:
            return True
        if lower in {"false", "0", "no"}:
            return False
    return default


def _parse_date_modifier(raw: Any) -> dict[str, int]:
    """Map ITA Matrix date modifier codes ('0', '1', '2', '10', '01') to minus/plus days."""
    code = str(raw if raw is not None else "0").strip()
    mapping = {
        "0": {"minus": 0, "plus": 0},
        "1": {"minus": 1, "plus": 1},
        "2": {"minus": 2, "plus": 2},
        "10": {"minus": 1, "plus": 0},
        "01": {"minus": 0, "plus": 1},
    }
    if code in mapping:
        return dict(mapping[code])
    if code.isdigit() and len(code) == 1:
        n = int(code)
        return {"minus": n, "plus": n}
    return {"minus": 0, "plus": 0}


def _normalize_codes(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip().upper() for x in raw if str(x).strip()]
    if isinstance(raw, str):
        return [x.strip().upper() for x in raw.split(",") if x.strip()]
    return []


def _parse_time_ranges(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    for item in raw:
        if isinstance(item, dict) and item.get("min") and item.get("max"):
            out.append({"min": str(item["min"]), "max": str(item["max"])})
    return out


def _build_slice_payload(
    *,
    origins: list[str],
    dests: list[str],
    date_str: str,
    modifier: Any = "0",
    is_arrival_date: bool = False,
    route_language: str | None = None,
    command_line: str | None = None,
    time_ranges: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "origins": origins,
        "destinations": dests,
        "date": date_str,
        "dateModifier": _parse_date_modifier(modifier),
        "isArrivalDate": is_arrival_date,
        "filter": {"warnings": {"values": []}},
        "selected": False,
    }
    if route_language:
        out["routeLanguage"] = str(route_language)
    if command_line:
        out["commandLine"] = str(command_line)
    if time_ranges:
        out["timeRanges"] = time_ranges
    return out


def build_alkali_search_payload(route: dict[str, Any], page_size: int = 50) -> dict[str, Any]:
    """Translate a route record into the verified Alkali POST /v1/search JSON payload."""
    raw_search = route.get("raw_search") if isinstance(route.get("raw_search"), dict) else {}
    options = raw_search.get("options") if isinstance(raw_search.get("options"), dict) else {}
    pax_raw = raw_search.get("pax") if isinstance(raw_search.get("pax"), dict) else {}

    cabin_raw = str(options.get("cabin") or route.get("cabin") or "COACH").strip().upper()
    cabin = _CABIN_WIRE.get(cabin_raw, cabin_raw)

    pax: dict[str, int] = {}
    for key in ("adults", "seniors", "youths", "children", "infantsInSeat", "infantsInLap"):
        val = pax_raw.get(key)
        if val is None and key == "adults":
            val = route.get("adults", 1)
        if val is None:
            continue
        try:
            count = int(val)
        except (TypeError, ValueError):
            continue
        if count > 0 or key == "adults":
            pax[key] = max(1, count) if key == "adults" else count
    if "adults" not in pax:
        pax["adults"] = 1

    stops_raw = str(
        options.get("stops")
        if options.get("stops") is not None
        else route.get("stops", "-1")
    ).strip()
    extra_stops_raw = options.get("extraStops")
    if extra_stops_raw is None:
        extra_stops_raw = route.get("extra_stops")

    if stops_raw == "0":
        max_legs_rel = 0
    elif extra_stops_raw is not None:
        try:
            max_legs_rel = max(0, int(extra_stops_raw))
        except (TypeError, ValueError):
            max_legs_rel = 1
    else:
        max_legs_rel = 1

    change_of_airport = _parse_bool(options.get("allowAirportChanges"), True)
    check_availability = _parse_bool(options.get("showOnlyAvailable"), True)

    slices: list[dict[str, Any]] = []
    raw_slices = raw_search.get("slices")
    if isinstance(raw_slices, list) and raw_slices:
        for sl in raw_slices:
            if not isinstance(sl, dict):
                continue
            origins = _normalize_codes(sl.get("origin") or sl.get("origins"))
            dests = _normalize_codes(sl.get("dest") or sl.get("destinations"))
            dates = sl.get("dates") if isinstance(sl.get("dates"), dict) else {}
            dep_date = str(dates.get("departureDate") or sl.get("date") or "").strip()
            if not origins or not dests or not dep_date:
                continue
            dep_type = str(dates.get("departureDateType") or "depart").lower()
            slices.append(
                _build_slice_payload(
                    origins=origins,
                    dests=dests,
                    date_str=dep_date,
                    modifier=dates.get("departureDateModifier", "0"),
                    is_arrival_date=(dep_type == "arrive"),
                    route_language=sl.get("routeLanguage") or sl.get("route_language"),
                    command_line=sl.get("commandLine") or sl.get("command_line"),
                    time_ranges=_parse_time_ranges(dates.get("departureDatePreferredTimes")),
                )
            )
            ret_date = str(dates.get("returnDate") or "").strip()
            if ret_date and len(raw_slices) == 1:
                ret_type = str(dates.get("returnDateType") or "depart").lower()
                slices.append(
                    _build_slice_payload(
                        origins=dests,
                        dests=origins,
                        date_str=ret_date,
                        modifier=dates.get("returnDateModifier", "0"),
                        is_arrival_date=(ret_type == "arrive"),
                        time_ranges=_parse_time_ranges(dates.get("returnDatePreferredTimes")),
                    )
                )
    else:
        for sl in route.get("slices") or []:
            if not isinstance(sl, dict):
                continue
            origins = _normalize_codes(sl.get("origin"))
            dests = _normalize_codes(sl.get("dest"))
            dep_date = str(sl.get("departure_date") or "").strip()
            if not origins or not dests or not dep_date:
                continue
            slices.append(
                _build_slice_payload(
                    origins=origins,
                    dests=dests,
                    date_str=dep_date,
                    route_language=sl.get("route_language"),
                    command_line=sl.get("command_line"),
                )
            )
            ret_date = str(sl.get("return_date") or "").strip()
            if ret_date:
                slices.append(
                    _build_slice_payload(
                        origins=dests,
                        dests=origins,
                        date_str=ret_date,
                    )
                )

    if not slices:
        raise ScrapeApiError(f"Route '{route.get('id')}' has no valid searchable slices.")

    # NOTE: Do NOT include 'internalUser' — Alkali rejects it with HTTP 400.
    inputs: dict[str, Any] = {
        "filter": {},
        "page": {"current": 1, "size": page_size},
        "pax": pax,
        "slices": slices,
        "firstDayOfWeek": "SUNDAY",
        "sliceIndex": 0,
        "sorts": "default",
        "cabin": cabin,
        "maxLegsRelativeToMin": max_legs_rel,
        "changeOfAirport": change_of_airport,
        "checkAvailability": check_availability,
    }

    currency_raw = options.get("currency") or route.get("currency")
    if isinstance(currency_raw, dict):
        code = str(currency_raw.get("code") or "").strip().upper()
        if code:
            inputs["currency"] = code
    elif isinstance(currency_raw, str) and currency_raw.strip():
        inputs["currency"] = currency_raw.strip().upper()

    sales_city = options.get("salesCity")
    if isinstance(sales_city, dict):
        code = str(sales_city.get("code") or "").strip().upper()
        if code:
            inputs["salesCity"] = code
    elif isinstance(sales_city, str) and sales_city.strip():
        inputs["salesCity"] = sales_city.strip().upper()

    return {
        "summarizers": list(DEFAULT_SUMMARIZERS),
        "inputs": inputs,
        "summarizerSet": "wholeTrip",
        "name": "specificDatesSlice",
    }


def build_multipart_batch_request(
    inner_body: dict[str, Any],
    api_key: str,
    boundary: str,
    path: str = "/v1/search",
) -> bytes:
    """Wrap an Alkali JSON call inside Google's multipart/mixed batch envelope."""
    body_json = json.dumps(inner_body, separators=(",", ":"))
    parts = [
        f"--{boundary}",
        "Content-Type: application/http",
        "Content-Transfer-Encoding: binary",
        f"Content-ID: <{boundary}+gapiRequest@googleapis.com>",
        "",
        f"POST {path}?key={api_key}&alt=json",
        "x-alkali-application-key: applications/matrix",
        "x-alkali-auth-apps-namespace: alkali_v2",
        "x-alkali-auth-entities-namespace: alkali_v2",
        "X-Requested-With: XMLHttpRequest",
        "Content-Type: application/json",
        "",
        body_json,
        f"--{boundary}--",
        "",
    ]
    return "\r\n".join(parts).encode("utf-8")


def _write_debug_response(debug_dir: Path | None, route_id: str, content: str) -> None:
    if debug_dir is None:
        return
    try:
        debug_dir.mkdir(parents=True, exist_ok=True)
        (debug_dir / f"debug_{route_id}_response.txt").write_text(
            content, encoding="utf-8"
        )
    except OSError:
        pass


def _extract_embedded_api_error(raw_text: str) -> str | None:
    start = raw_text.find("{")
    end = raw_text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(raw_text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
        err = parsed["error"]
        code = err.get("code")
        msg = err.get("message") or str(err)
        return f"Alkali API error {code}: {msg}" if code else f"Alkali API error: {msg}"
    return None


def _is_key_error(message: str) -> bool:
    lower = message.lower()
    return "api key" in lower or "api_key_invalid" in lower or "key invalid" in lower


def scrape_route(
    route: dict[str, Any],
    timeout_ms: int = 60000,
    timeout_s: float | None = None,
    debug_dir: Path | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Query ITA Matrix's Alkali /v1/search API directly for a single route."""
    route_id = str(route.get("id") or "route")
    timeout = float(timeout_s) if timeout_s is not None else max(10.0, timeout_ms / 1000.0)
    payload = build_alkali_search_payload(route)

    env_key_set = bool(os.environ.get(API_KEY_ENV_VAR, "").strip())
    refreshed_key = False
    last_transient: Exception | None = None

    for attempt in range(2):
        api_key = resolve_api_key(timeout=min(20.0, timeout), force_refresh=refreshed_key)
        boundary = f"batch{secrets.randbelow(10**19)}"
        body = build_multipart_batch_request(payload, api_key, boundary)
        url = f"{BATCH_URL}?%24ct=multipart%2Fmixed%3B%20boundary%3D{boundary}"
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Origin": ORIGIN,
                "Referer": f"{ORIGIN}/",
                "Accept": "*/*",
                "Accept-Language": "en-US,en;q=0.9",
                "Content-Type": "text/plain; charset=UTF-8",
            },
        )

        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_text = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            _write_debug_response(debug_dir, route_id, f"HTTP {exc.code}\n{err_body}")
            if exc.code in (403, 429):
                raise ScrapeBlockedError(
                    f"ITA Matrix returned HTTP {exc.code} (rate-limited or blocked)."
                ) from exc
            if exc.code >= 500 and attempt == 0:
                last_transient = ScrapeApiError(f"HTTP {exc.code} from Alkali API.")
                time.sleep(2.0)
                continue
            if exc.code == 400 and not env_key_set and not refreshed_key and _is_key_error(err_body):
                refreshed_key = True
                continue
            raise ScrapeApiError(f"HTTP {exc.code} from Alkali API: {err_body[:300]}") from exc
        except (TimeoutError, urllib.error.URLError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
                last_transient = ScrapeTimeoutError(
                    f"Timed out after {int(timeout)}s calling Alkali API for '{route_id}'."
                )
            else:
                last_transient = ScrapeApiError(f"Network error calling Alkali API: {reason}")
            if attempt == 0:
                time.sleep(2.0)
                continue
            raise last_transient from exc

        block_reason = detect_block_or_captcha(url, raw_text)
        if block_reason:
            _write_debug_response(debug_dir, route_id, raw_text)
            raise ScrapeBlockedError(block_reason)

        api_error = _extract_embedded_api_error(raw_text)
        if api_error:
            _write_debug_response(debug_dir, route_id, raw_text)
            if not env_key_set and not refreshed_key and _is_key_error(api_error):
                refreshed_key = True
                continue
            raise ScrapeApiError(api_error)

        parsed = parse_alkali_response(raw_text)
        if parsed is not None:
            return parsed

        _write_debug_response(debug_dir, route_id, raw_text)
        raise ScrapeApiError(
            f"Alkali API returned an unexpected payload without solutionList for '{route_id}'."
        )

    assert last_transient is not None
    raise last_transient
