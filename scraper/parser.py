"""Parsers for ITA Matrix Alkali JSON/Batch responses, DOM fallback, and block detection."""

from __future__ import annotations

import json
import re
from typing import Any

SYMBOL_TO_CURRENCY: list[tuple[str, str]] = [
    ("NT$", "TWD"),
    ("US$", "USD"),
    ("CA$", "CAD"),
    ("AU$", "AUD"),
    ("HK$", "HKD"),
    ("SG$", "SGD"),
    ("NZ$", "NZD"),
    ("CN¥", "CNY"),
    ("JP¥", "JPY"),
    ("€", "EUR"),
    ("£", "GBP"),
    ("₹", "INR"),
    ("₩", "KRW"),
    ("฿", "THB"),
    ("₫", "VND"),
    ("₱", "PHP"),
    ("$", "USD"),
    ("¥", "JPY"),
]

ISO_PREFIX_RE = re.compile(r"^\s*([A-Z]{3})\s*([0-9][0-9.,\s]*)\s*$")
ISO_SUFFIX_RE = re.compile(r"^\s*([0-9][0-9.,\s]*)\s*([A-Z]{3})\s*$")
DOM_PRICE_RE = re.compile(
    r"(?:NT\$|US\$|CA\$|AU\$|HK\$|SG\$|NZ\$|CN¥|JP¥|[€£₹₩฿₫₱$¥]|[A-Z]{3})\s*[0-9]{1,3}(?:[.,][0-9]{3})*(?:[.,][0-9]{1,2})?"
    r"|[0-9]{1,3}(?:[.,][0-9]{3})*(?:[.,][0-9]{1,2})?\s*(?:USD|EUR|GBP|TWD|JPY|CNY|CHF|CAD|AUD|HKD|SGD|KRW|THB)",
)
STOPS_RE = re.compile(r"\b(\d+)\s+stops?\b", re.IGNORECASE)
NONSTOP_RE = re.compile(r"\bnon[-\s]?stop|direct\b", re.IGNORECASE)
DURATION_RE = re.compile(r"\b(?:(\d+)\s*h(?:r|rs|our|ours)?)?\s*(?:(\d+)\s*m(?:in|ins)?)?\b", re.IGNORECASE)
FLIGHT_NUM_RE = re.compile(r"\b([A-Z0-9]{2}\s?\d{1,4})\b")

BLOCK_URL_PATTERNS = (
    "/sorry/",
    "google.com/sorry",
    "accounts.google.com",
    "captcha",
)

BLOCK_TEXT_PATTERNS = (
    "unusual traffic from your computer network",
    "not a robot",
    "verify you are human",
    "recaptcha",
    "automated queries",
    "our systems have detected unusual traffic",
    "please solve the captcha",
)

NO_FLIGHTS_PATTERNS = (
    "no flights found",
    "no results found",
    "could not find any flights",
    "there are no flights matching",
)


def _normalize_numeric_amount(raw_number: str) -> float:
    cleaned = raw_number.strip().replace("\u00a0", "").replace(" ", "")
    if not cleaned:
        raise ValueError(f"Empty numeric price string: {raw_number!r}")

    if "," in cleaned and "." in cleaned:
        # Whichever separator appears last is the decimal mark.
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "." in cleaned:
        parts = cleaned.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) >= 1):
            # Likely thousands separator (e.g. "8.520" or "1.234.567")
            cleaned = cleaned.replace(".", "")

    return float(cleaned)


def parse_price_string(display_total: str) -> tuple[float, str]:
    """Parse formatted prices like 'TWD8,520', 'EUR450.50', '€450', 'NT$8,520'."""
    if not isinstance(display_total, str) or not display_total.strip():
        raise ValueError(f"Invalid price string: {display_total!r}")

    text = display_total.strip()

    # Check explicit 3-letter ISO currency prefix/suffix first.
    match = ISO_PREFIX_RE.match(text)
    if match:
        return _normalize_numeric_amount(match.group(2)), match.group(1)

    match = ISO_SUFFIX_RE.match(text)
    if match:
        return _normalize_numeric_amount(match.group(1)), match.group(2)

    # Check well-known currency symbols (longest prefixes first so NT$ beats $).
    for symbol, currency in SYMBOL_TO_CURRENCY:
        if text.startswith(symbol):
            rest = text[len(symbol) :].strip()
            return _normalize_numeric_amount(rest), currency
        if text.endswith(symbol):
            rest = text[: -len(symbol)].strip()
            return _normalize_numeric_amount(rest), currency

    # Fallback: extract first leading ISO code + digits.
    fallback = re.search(r"([A-Z]{3})\s*([0-9][0-9.,]*)", text)
    if fallback:
        return _normalize_numeric_amount(fallback.group(2)), fallback.group(1)

    raise ValueError(f"Could not parse currency and amount from {display_total!r}")


def extract_json_objects_from_batch(body: str) -> list[dict[str, Any]]:
    """Extract JSON dict objects from plain JSON or Google multipart/mixed batch responses."""
    if not body or not body.strip():
        return []

    stripped = body.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                return [obj]
        except json.JSONDecodeError:
            pass
    elif stripped.startswith("["):
        try:
            arr = json.loads(stripped)
            if isinstance(arr, list):
                return [item for item in arr if isinstance(item, dict)]
        except json.JSONDecodeError:
            pass

    decoder = json.JSONDecoder()
    objects: list[dict[str, Any]] = []
    pos = 0
    length = len(body)

    while pos < length:
        brace_idx = body.find("{", pos)
        if brace_idx == -1:
            break
        try:
            obj, end_idx = decoder.raw_decode(body, brace_idx)
        except json.JSONDecodeError:
            pos = brace_idx + 1
            continue

        if isinstance(obj, dict):
            objects.append(obj)
            pos = end_idx
        else:
            pos = brace_idx + 1

    return objects


def _find_solution_lists(node: Any, depth: int = 0) -> list[dict[str, Any]]:
    """Recursively locate 'solutionList' dicts in parsed Alkali payloads."""
    if depth > 6:
        return []
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        sol_list = node.get("solutionList")
        if isinstance(sol_list, dict):
            found.append(sol_list)
        for key, value in node.items():
            if key != "solutionList" and isinstance(value, (dict, list)):
                found.extend(_find_solution_lists(value, depth + 1))
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                found.extend(_find_solution_lists(item, depth + 1))
    return found


def _extract_solution_price(solution: dict[str, Any]) -> tuple[float, str, str] | None:
    for key in ("displayTotal", "saleTotal", "displayBasePrice", "total"):
        val = solution.get(key)
        if isinstance(val, str) and val.strip():
            try:
                amount, currency = parse_price_string(val)
                return amount, currency, val.strip()
            except ValueError:
                continue
    return None


def _normalize_solution(solution: dict[str, Any]) -> dict[str, Any] | None:
    parsed_price = _extract_solution_price(solution)
    if parsed_price is None:
        return None
    price, currency, display_total = parsed_price

    itinerary = solution.get("itinerary") if isinstance(solution.get("itinerary"), dict) else {}
    raw_slices = itinerary.get("slices") if isinstance(itinerary.get("slices"), list) else []

    carriers: list[str] = []
    carrier_names: list[str] = []
    flight_numbers: list[str] = []
    stops_count = 0
    duration_minutes = 0
    departure = None
    arrival = None

    carriers_top = itinerary.get("carriers")
    if isinstance(carriers_top, list):
        for c in carriers_top:
            if isinstance(c, dict):
                code = str(c.get("code") or "").strip().upper()
                name = str(c.get("shortName") or c.get("name") or "").strip()
                if code and code not in carriers:
                    carriers.append(code)
                if name and name not in carrier_names:
                    carrier_names.append(name)
            elif isinstance(c, str) and c.strip():
                code = c.strip().upper()
                if code not in carriers:
                    carriers.append(code)

    if not carriers:
        ext = itinerary.get("ext") if isinstance(itinerary.get("ext"), dict) else {}
        for fallback_carrier in (itinerary.get("singleCarrier"), ext.get("dominantCarrier")):
            if isinstance(fallback_carrier, dict):
                code = str(fallback_carrier.get("code") or "").strip().upper()
                name = str(fallback_carrier.get("shortName") or fallback_carrier.get("name") or "").strip()
                if code and code not in carriers:
                    carriers.append(code)
                if name and name not in carrier_names:
                    carrier_names.append(name)

    if isinstance(itinerary.get("duration"), (int, float)):
        duration_minutes = int(itinerary["duration"])
    total_slice_duration = 0

    for sl in raw_slices:
        if not isinstance(sl, dict):
            continue
        if departure is None and isinstance(sl.get("departure"), str):
            departure = sl["departure"]
        if isinstance(sl.get("arrival"), str):
            arrival = sl["arrival"]

        if isinstance(sl.get("duration"), (int, float)):
            total_slice_duration += int(sl["duration"])

        # Real Alkali responses often place flight codes on sl['flights'] while
        # sl['segments'] only holds pricing metadata (no nested flight/carrier).
        slice_flights: list[str] = []
        if isinstance(sl.get("flights"), list):
            for fl in sl["flights"]:
                if isinstance(fl, str) and fl.strip():
                    label = fl.strip()
                    slice_flights.append(label)
                    flight_numbers.append(label)

        segments = sl.get("segments")
        segment_has_flight_meta = False
        if isinstance(segments, list) and segments:
            for seg in segments:
                if not isinstance(seg, dict):
                    continue
                carrier = seg.get("carrier")
                code = ""
                if isinstance(carrier, dict):
                    segment_has_flight_meta = True
                    code = str(carrier.get("code") or "").strip().upper()
                    name = str(carrier.get("shortName") or carrier.get("name") or "").strip()
                    if code and code not in carriers:
                        carriers.append(code)
                    if name and name not in carrier_names:
                        carrier_names.append(name)
                elif isinstance(carrier, str) and carrier.strip():
                    segment_has_flight_meta = True
                    code = carrier.strip().upper()
                    if code not in carriers:
                        carriers.append(code)

                flight_info = seg.get("flight")
                if isinstance(flight_info, dict):
                    segment_has_flight_meta = True
                    fc = str(flight_info.get("carrier") or code).strip().upper()
                    fn = str(flight_info.get("number") or "").strip()
                    if fn:
                        label = f"{fc}{fn}" if fc else fn
                        if label not in flight_numbers:
                            flight_numbers.append(label)

        if isinstance(sl.get("stops"), list):
            stops_count += len(sl["stops"])
        elif slice_flights:
            stops_count += max(0, len(slice_flights) - 1)
        elif isinstance(segments, list) and segments and segment_has_flight_meta:
            stops_count += max(0, len(segments) - 1)

    if duration_minutes == 0 and total_slice_duration > 0:
        duration_minutes = total_slice_duration

    if not carriers and flight_numbers:
        for fn in flight_numbers:
            prefix = re.match(r"^([A-Z0-9]{2})", fn)
            if prefix and prefix.group(1) not in carriers:
                carriers.append(prefix.group(1))

    return {
        "price": round(price, 2),
        "currency": currency,
        "display_total": display_total,
        "carriers": carriers,
        "carrier_names": carrier_names,
        "stops": stops_count,
        "duration_minutes": duration_minutes or None,
        "departure": departure,
        "arrival": arrival,
        "flight_numbers": flight_numbers,
    }


def parse_alkali_response(body: str) -> dict[str, Any] | None:
    """Parse an ITA Matrix Alkali search response body into normalized scrape results."""
    objects = extract_json_objects_from_batch(body)
    if not objects:
        return None

    solution_lists: list[dict[str, Any]] = []
    for obj in objects:
        solution_lists.extend(_find_solution_lists(obj))

    if not solution_lists:
        return None

    normalized_solutions: list[dict[str, Any]] = []
    saw_empty_solution_list = False

    for sol_list in solution_lists:
        solutions = sol_list.get("solutions")
        if isinstance(solutions, list):
            if not solutions:
                saw_empty_solution_list = True
                continue
            for sol in solutions:
                if isinstance(sol, dict):
                    norm = _normalize_solution(sol)
                    if norm is not None:
                        normalized_solutions.append(norm)
        elif sol_list.get("solutionCount") in (0, "0"):
            saw_empty_solution_list = True

    if normalized_solutions:
        normalized_solutions.sort(key=lambda item: item["price"])
        cheapest = normalized_solutions[0]
        return {
            "status": "ok",
            "currency": cheapest["currency"],
            "min_price": cheapest["price"],
            "display_total": cheapest["display_total"],
            "solution_count": len(normalized_solutions),
            "cheapest": cheapest,
            "top_itineraries": normalized_solutions[:5],
            "capture_method": "network",
        }

    if saw_empty_solution_list:
        return {
            "status": "no_flights",
            "currency": None,
            "min_price": None,
            "display_total": None,
            "solution_count": 0,
            "cheapest": None,
            "top_itineraries": [],
            "capture_method": "network",
        }

    return None


def _parse_duration_minutes(text: str) -> int | None:
    for match in DURATION_RE.finditer(text):
        hours_str, mins_str = match.group(1), match.group(2)
        if not hours_str and not mins_str:
            continue
        hours = int(hours_str) if hours_str else 0
        mins = int(mins_str) if mins_str else 0
        total = hours * 60 + mins
        if total >= 20:
            return total
    return None


def parse_dom_rows(rows_text: list[str]) -> dict[str, Any] | None:
    """Fallback parser extracting prices and basic flight info from Angular Material row text."""
    itineraries: list[dict[str, Any]] = []

    for row in rows_text:
        if not row or not row.strip():
            continue
        price_match = DOM_PRICE_RE.search(row)
        if not price_match:
            continue
        display_total = price_match.group(0).strip()
        try:
            price, currency = parse_price_string(display_total)
        except ValueError:
            continue

        stops = 0
        if NONSTOP_RE.search(row):
            stops = 0
        else:
            stop_match = STOPS_RE.search(row)
            if stop_match:
                stops = int(stop_match.group(1))

        duration_minutes = _parse_duration_minutes(row)
        flight_numbers = [
            m.replace(" ", "") for m in FLIGHT_NUM_RE.findall(row)
        ][:4]

        carriers: list[str] = []
        for fn in flight_numbers:
            code = fn[:2]
            if code.isalpha() and code not in carriers:
                carriers.append(code)

        itineraries.append(
            {
                "price": round(price, 2),
                "currency": currency,
                "display_total": display_total,
                "carriers": carriers,
                "carrier_names": [],
                "stops": stops,
                "duration_minutes": duration_minutes,
                "departure": None,
                "arrival": None,
                "flight_numbers": flight_numbers,
            }
        )

    if not itineraries:
        return None

    itineraries.sort(key=lambda item: item["price"])
    cheapest = itineraries[0]
    return {
        "status": "ok",
        "currency": cheapest["currency"],
        "min_price": cheapest["price"],
        "display_total": cheapest["display_total"],
        "solution_count": len(itineraries),
        "cheapest": cheapest,
        "top_itineraries": itineraries[:5],
        "capture_method": "dom",
    }


def detect_block_or_captcha(url: str, page_text: str) -> str | None:
    """Return a reason string if the page appears to be a CAPTCHA or bot block."""
    lower_url = (url or "").lower()
    for pattern in BLOCK_URL_PATTERNS:
        if pattern in lower_url:
            return f"Blocked or redirected to verification URL matching '{pattern}'."

    lower_text = (page_text or "").lower()
    for pattern in BLOCK_TEXT_PATTERNS:
        if pattern in lower_text:
            return f"Detected anti-bot/CAPTCHA challenge text matching '{pattern}'."

    return None


def detect_no_flights_text(page_text: str) -> bool:
    """Return True if the page clearly indicates no matching flights exist."""
    lower_text = (page_text or "").lower()
    return any(pattern in lower_text for pattern in NO_FLIGHTS_PATTERNS)
