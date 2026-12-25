"""ITA Matrix URL decoder, cleaner, and metadata extractor (stdlib only)."""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import parse_qs, quote, quote_plus, unquote, urlparse

ALLOWED_HOST_SUFFIX = "matrix.itasoftware.com"
ALLOWED_PATHS = {"/itinerary", "/flights", "/calendar", "/search", "/"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SLUG_RE = re.compile(r"[^a-z0-9]+")


class InvalidItaMatrixUrlError(ValueError):
    """Raised when a URL is not a valid ITA Matrix search/itinerary link."""


@dataclass(frozen=True)
class ParsedRoute:
    """Normalized route metadata extracted from an ITA Matrix URL."""

    default_id: str
    default_name: str
    search_url: str
    raw_search: dict[str, Any]
    trip_type: str
    slices: list[dict[str, Any]]
    cabin: str
    adults: int
    stops: str
    extra_stops: str
    currency: str | None = None
    is_calendar: bool = False
    had_solution: bool = False
    google_flights_url: str = ""
    original_url: str = field(default="", repr=False)

    def to_route_record(
        self,
        *,
        route_id: str | None = None,
        name: str | None = None,
        notes: str = "",
        enabled: bool = True,
        added_at: str | None = None,
    ) -> dict[str, Any]:
        timestamp = added_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
        return {
            "id": route_id or self.default_id,
            "name": name or self.default_name,
            "enabled": enabled,
            "trip_type": self.trip_type,
            "is_calendar": self.is_calendar,
            "slices": self.slices,
            "cabin": self.cabin,
            "adults": self.adults,
            "stops": self.stops,
            "extra_stops": self.extra_stops,
            "currency": self.currency,
            "search_url": self.search_url,
            "google_flights_url": self.google_flights_url,
            "raw_search": self.raw_search,
            "notes": notes,
            "added_at": timestamp,
        }


def _decode_search_payload(search_param: str) -> dict[str, Any]:
    """Decode a URL-encoded, standard or URL-safe Base64 JSON search parameter."""
    candidate = unquote(search_param).strip()
    # Some tools turn '+' into spaces in query strings.
    candidate = candidate.replace(" ", "+")
    # Convert URL-safe base64 alphabet to standard alphabet.
    candidate = candidate.replace("-", "+").replace("_", "/")
    # Restore omitted padding.
    missing_padding = len(candidate) % 4
    if missing_padding:
        candidate += "=" * (4 - missing_padding)

    try:
        raw_bytes = base64.b64decode(candidate, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidItaMatrixUrlError(
            f"Could not Base64-decode the 'search' parameter: {exc}"
        ) from exc

    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidItaMatrixUrlError(
            f"Decoded 'search' parameter is not valid UTF-8 JSON: {exc}"
        ) from exc

    if not isinstance(payload, dict):
        raise InvalidItaMatrixUrlError("Decoded ITA Matrix search payload must be a JSON object.")

    return payload


def _encode_search_payload(payload: dict[str, Any]) -> str:
    """Encode a cleaned ITA Matrix search dict into a URL-safe query value."""
    compact_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    b64 = base64.b64encode(compact_json.encode("utf-8")).decode("ascii")
    return quote(b64, safe="")


def _slugify(value: str) -> str:
    slug = SLUG_RE.sub("-", value.lower()).strip("-")
    return slug or "route"


def _normalize_code_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(item).strip().upper() for item in raw if str(item).strip()]
    if isinstance(raw, str) and raw.strip():
        return [part.strip().upper() for part in raw.split(",") if part.strip()]
    return []


def _extract_slices(raw_slices: list[Any]) -> tuple[list[dict[str, Any]], bool]:
    normalized: list[dict[str, Any]] = []
    is_calendar = False

    for index, raw_slice in enumerate(raw_slices):
        if not isinstance(raw_slice, dict):
            raise InvalidItaMatrixUrlError(f"Slice #{index + 1} is not a JSON object.")

        origins = _normalize_code_list(raw_slice.get("origin"))
        dests = _normalize_code_list(raw_slice.get("dest"))
        if not origins or not dests:
            raise InvalidItaMatrixUrlError(
                f"Slice #{index + 1} must contain non-empty 'origin' and 'dest' airport codes."
            )

        dates = raw_slice.get("dates")
        dates_dict = dates if isinstance(dates, dict) else {}
        search_date_type = str(dates_dict.get("searchDateType") or "specific")
        if search_date_type.lower() == "calendar":
            is_calendar = True

        dep_date = str(dates_dict.get("departureDate") or "").strip() or None
        ret_date = str(dates_dict.get("returnDate") or "").strip() or None

        slice_entry: dict[str, Any] = {
            "origin": origins,
            "dest": dests,
            "search_date_type": search_date_type,
            "departure_date": dep_date,
        }
        if ret_date:
            slice_entry["return_date"] = ret_date
        if raw_slice.get("routeLanguage"):
            slice_entry["route_language"] = str(raw_slice["routeLanguage"])
        if raw_slice.get("commandLine"):
            slice_entry["command_line"] = str(raw_slice["commandLine"])

        normalized.append(slice_entry)

    return normalized, is_calendar


def _infer_trip_type(raw_type: Any, slices: list[dict[str, Any]]) -> str:
    if isinstance(raw_type, str) and raw_type.strip():
        return raw_type.strip().lower()
    if len(slices) == 1:
        return "one-way"
    if (
        len(slices) == 2
        and slices[0]["origin"] == slices[1]["dest"]
        and slices[0]["dest"] == slices[1]["origin"]
    ):
        return "round-trip"
    return "multi-city"


def _build_default_id(
    trip_type: str, slices: list[dict[str, Any]], is_calendar: bool
) -> str:
    first = slices[0]
    parts = ["-".join(first["origin"]), "-".join(first["dest"])]

    if trip_type == "round-trip" and len(slices) >= 2:
        dep = first.get("departure_date") or ""
        ret = first.get("return_date") or slices[1].get("departure_date") or ""
        if dep:
            parts.append(dep)
        if ret:
            parts.append(ret)
    elif trip_type == "multi-city" and len(slices) > 1:
        parts.append("-".join(slices[-1]["dest"]))
        if first.get("departure_date"):
            parts.append(first["departure_date"])
        parts.append(f"{len(slices)}legs")
    else:
        if first.get("departure_date"):
            parts.append(first["departure_date"])

    if is_calendar:
        parts.append("cal")

    return _slugify("-".join(parts))


def _build_default_name(trip_type: str, slices: list[dict[str, Any]]) -> str:
    first = slices[0]
    orig_str = "/".join(first["origin"])
    dest_str = "/".join(first["dest"])
    dep = first.get("departure_date") or ""

    if trip_type == "round-trip" and len(slices) >= 2:
        ret = first.get("return_date") or slices[1].get("departure_date") or ""
        dates_label = f"{dep} – {ret}" if dep and ret else (dep or ret)
        label = f"{orig_str} ⇄ {dest_str}"
        return f"{label} ({dates_label})" if dates_label else label

    if trip_type == "multi-city" and len(slices) > 1:
        hops = [orig_str] + ["/".join(s["dest"]) for s in slices]
        label = " → ".join(hops)
        return f"{label} ({dep})" if dep else label

    label = f"{orig_str} → {dest_str}"
    return f"{label} ({dep})" if dep else label


def build_google_flights_url(
    trip_type: str, slices: list[dict[str, Any]], cabin: str = "COACH"
) -> str:
    """Build a durable Google Flights deep link (no expiring session IDs)."""
    if not slices:
        return "https://www.google.com/travel/flights"

    cabin_map = {
        "PREMIUM-COACH": "premium economy",
        "PREMIUM_COACH": "premium economy",
        "BUSINESS": "business class",
        "FIRST": "first class",
    }
    cabin_phrase = cabin_map.get(cabin.upper(), "")

    first = slices[0]
    origin = first["origin"][0]
    dest = first["dest"][0]
    dep = first.get("departure_date") or ""

    if trip_type == "round-trip" and len(slices) >= 2:
        ret = first.get("return_date") or slices[1].get("departure_date") or ""
        parts = ["Flights", "to", dest, "from", origin]
        if dep:
            parts.extend(["on", dep])
        if ret:
            parts.extend(["through", ret])
    elif trip_type == "multi-city" and len(slices) > 1:
        parts = ["Flights"]
        for idx, sl in enumerate(slices):
            o = sl["origin"][0]
            d = sl["dest"][0]
            dt = sl.get("departure_date") or ""
            if idx > 0:
                parts.append("then")
            parts.extend(["from", o, "to", d])
            if dt:
                parts.extend(["on", dt])
    else:
        parts = ["Flights", "to", dest, "from", origin]
        if dep:
            parts.extend(["on", dep])
        parts.append("oneway")

    if cabin_phrase:
        parts.append(cabin_phrase)

    return f"https://www.google.com/travel/flights?q={quote_plus(' '.join(parts))}"


def parse_itamatrix_url(url: str) -> ParsedRoute:
    """Parse any ITA Matrix URL, strip ephemeral session state, and build a durable URL."""
    if not isinstance(url, str) or not url.strip():
        raise InvalidItaMatrixUrlError("URL must be a non-empty string.")

    cleaned_input = url.strip()
    parsed = urlparse(cleaned_input)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not (
        host == ALLOWED_HOST_SUFFIX or host.endswith(f".{ALLOWED_HOST_SUFFIX}")
    ):
        raise InvalidItaMatrixUrlError(
            f"Expected a https://matrix.itasoftware.com/... URL, got: {cleaned_input!r}"
        )

    path = parsed.path.rstrip("/") or "/"
    if path not in ALLOWED_PATHS:
        raise InvalidItaMatrixUrlError(
            f"Unsupported ITA Matrix path '{parsed.path}'. Expected one of {sorted(ALLOWED_PATHS)}."
        )

    params = parse_qs(parsed.query, keep_blank_values=False)
    search_values = params.get("search")
    if not search_values or not search_values[0].strip():
        raise InvalidItaMatrixUrlError(
            "ITA Matrix URL is missing the 'search' query parameter."
        )

    payload = _decode_search_payload(search_values[0])

    # Remove ephemeral session/solution keys so the search link remains reusable.
    had_solution = "solution" in payload
    clean_payload = {k: v for k, v in payload.items() if k != "solution"}

    raw_slices = clean_payload.get("slices")
    if not isinstance(raw_slices, list) or not raw_slices:
        raise InvalidItaMatrixUrlError(
            "ITA Matrix search payload must contain a non-empty 'slices' array."
        )

    slices, is_calendar = _extract_slices(raw_slices)
    trip_type = _infer_trip_type(clean_payload.get("type"), slices)

    options = clean_payload.get("options") if isinstance(clean_payload.get("options"), dict) else {}
    pax = clean_payload.get("pax") if isinstance(clean_payload.get("pax"), dict) else {}

    cabin = str(options.get("cabin") or "COACH").upper()
    stops = str(options.get("stops") if options.get("stops") is not None else "-1")
    extra_stops = str(options.get("extraStops") if options.get("extraStops") is not None else "0")

    currency_raw = options.get("currency")
    if isinstance(currency_raw, dict):
        currency = str(currency_raw.get("code") or "").upper() or None
    elif isinstance(currency_raw, str) and currency_raw.strip():
        currency = currency_raw.strip().upper()
    else:
        currency = None

    try:
        adults = max(1, int(pax.get("adults", 1)))
    except (TypeError, ValueError):
        adults = 1

    # ITA Matrix deep links expire without an active server session.
    # Store bare /search as Matrix entry point and build a durable Google Flights link.
    search_url = "https://matrix.itasoftware.com/search"
    google_flights_url = build_google_flights_url(trip_type, slices, cabin)

    return ParsedRoute(
        default_id=_build_default_id(trip_type, slices, is_calendar),
        default_name=_build_default_name(trip_type, slices),
        search_url=search_url,
        raw_search=clean_payload,
        trip_type=trip_type,
        slices=slices,
        cabin=cabin,
        adults=adults,
        stops=stops,
        extra_stops=extra_stops,
        currency=currency,
        is_calendar=is_calendar,
        had_solution=had_solution,
        google_flights_url=google_flights_url,
        original_url=cleaned_input,
    )


def _extract_concrete_dates(route: dict[str, Any]) -> list[date]:
    found: list[date] = []
    for sl in route.get("slices") or []:
        if not isinstance(sl, dict):
            continue
        for key in ("departure_date", "return_date"):
            raw = sl.get(key)
            if isinstance(raw, str) and DATE_RE.match(raw):
                try:
                    found.append(date.fromisoformat(raw))
                except ValueError:
                    continue
    return found


def is_route_expired(route: dict[str, Any], today_utc: date | None = None) -> bool:
    """Return True only when all concrete slice dates are strictly before today_utc."""
    today = today_utc or datetime.now(timezone.utc).date()
    dates = _extract_concrete_dates(route)
    if not dates:
        return False
    return all(d < today for d in dates)
