import base64
import json
import unittest
from datetime import date
from urllib.parse import quote

from scraper.itamatrix import (
    InvalidItaMatrixUrlError,
    is_route_expired,
    parse_itamatrix_url,
)

USER_RMQ_TFU_URL = (
    "https://matrix.itasoftware.com/itinerary?search="
    "eyJ0eXBlIjoib25lLXdheSIsInNsaWNlcyI6W3sib3JpZ2luIjpbIlJNUSJdLCJkZXN0IjpbIlRGVSJd"
    "LCJkYXRlcyI6eyJzZWFyY2hEYXRlVHlwZSI6InNwZWNpZmljIiwiZGVwYXJ0dXJlRGF0ZSI6IjIwMjct"
    "MDMtMzEiLCJkZXBhcnR1cmVEYXRlVHlwZSI6ImRlcGFydCIsImRlcGFydHVyZURhdGVNb2RpZmllciI6"
    "IjAiLCJkZXBhcnR1cmVEYXRlUHJlZmVycmVkVGltZXMiOltdLCJyZXR1cm5EYXRlVHlwZSI6ImRlcGFy"
    "dCIsInJldHVybkRhdGVNb2RpZmllciI6IjAiLCJyZXR1cm5EYXRlUHJlZmVycmVkVGltZXMiOltdfX1d"
    "LCJvcHRpb25zIjp7ImNhYmluIjoiQ09BQ0giLCJzdG9wcyI6Ii0xIiwiZXh0cmFTdG9wcyI6IjEiLCJh"
    "bGxvd0FpcnBvcnRDaGFuZ2VzIjoidHJ1ZSIsInNob3dPbmx5QXZhaWxhYmxlIjoidHJ1ZSJ9LCJwYXgi"
    "OnsiYWR1bHRzIjoiMSJ9LCJzb2x1dGlvbiI6eyJzZXNzaW9uSWQiOiJ2ejIwbGw2Q2MzeWlsWjJPUHhp"
    "bFE4VmZNIiwic3VtbWFyaXplUmVxdWVzdCI6dHJ1ZSwic29sdXRpb25TZXRJZCI6IjBiaUUwbjZDcVpn"
    "UVNxMVpXeDdIb2dKIiwic29sdXRpb25TZWxlY3Rpb24iOiJjWjR3blJSQjhlQ1ViV2UyRTZZcFQ3MDAx"
    "In19"
)


def _make_url(payload: dict, path: str = "/flights", urlsafe: bool = False, strip_pad: bool = False, urlencode: bool = True) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = (base64.urlsafe_b64encode(raw) if urlsafe else base64.b64encode(raw)).decode("ascii")
    if strip_pad:
        b64 = b64.rstrip("=")
    if urlencode:
        b64 = quote(b64, safe="")
    return f"https://matrix.itasoftware.com{path}?search={b64}"


class TestItaMatrixUrlParsing(unittest.TestCase):
    def test_user_rmq_tfu_url_strips_solution_and_preserves_criteria(self) -> None:
        parsed = parse_itamatrix_url(USER_RMQ_TFU_URL)

        self.assertEqual(parsed.default_id, "rmq-tfu-2027-03-31")
        self.assertEqual(parsed.default_name, "RMQ → TFU (2027-03-31)")
        self.assertEqual(parsed.trip_type, "one-way")
        self.assertEqual(parsed.cabin, "COACH")
        self.assertEqual(parsed.adults, 1)
        self.assertEqual(parsed.stops, "-1")
        self.assertEqual(parsed.extra_stops, "1")
        self.assertTrue(parsed.had_solution)
        self.assertFalse(parsed.is_calendar)
        self.assertNotIn("solution", parsed.raw_search)
        self.assertEqual(parsed.search_url, "https://matrix.itasoftware.com/search")
        self.assertEqual(
            parsed.google_flights_url,
            "https://www.google.com/travel/flights?q=Flights+to+TFU+from+RMQ+on+2027-03-31+oneway",
        )
        self.assertEqual(parsed.slices[0]["origin"], ["RMQ"])
        self.assertEqual(parsed.slices[0]["dest"], ["TFU"])
        self.assertEqual(parsed.slices[0]["departure_date"], "2027-03-31")

        # Re-parsing a rebuilt /search?search=... URL should be idempotent.
        rebuilt_url = _make_url(parsed.raw_search, path="/search")
        reparsed = parse_itamatrix_url(rebuilt_url)
        self.assertFalse(reparsed.had_solution)
        self.assertEqual(reparsed.raw_search, parsed.raw_search)
        self.assertEqual(reparsed.google_flights_url, parsed.google_flights_url)

    def test_round_trip_url_and_url_safe_unpadded_base64(self) -> None:
        payload = {
            "type": "round-trip",
            "slices": [
                {
                    "origin": ["AMS"],
                    "dest": ["TPE"],
                    "dates": {"searchDateType": "specific", "departureDate": "2027-05-01"},
                },
                {
                    "origin": ["TPE"],
                    "dest": ["AMS"],
                    "dates": {"searchDateType": "specific", "departureDate": "2027-05-15"},
                },
            ],
            "options": {"cabin": "BUSINESS", "stops": "1", "currency": "EUR"},
            "pax": {"adults": "2"},
        }
        url = _make_url(payload, path="/flights", urlsafe=True, strip_pad=True, urlencode=False)
        parsed = parse_itamatrix_url(url)

        self.assertEqual(parsed.trip_type, "round-trip")
        self.assertEqual(parsed.default_id, "ams-tpe-2027-05-01-2027-05-15")
        self.assertEqual(parsed.default_name, "AMS ⇄ TPE (2027-05-01 – 2027-05-15)")
        self.assertEqual(parsed.cabin, "BUSINESS")
        self.assertEqual(parsed.adults, 2)
        self.assertEqual(parsed.currency, "EUR")

    def test_calendar_url_routes_to_calendar_path(self) -> None:
        payload = {
            "type": "one-way",
            "slices": [
                {
                    "origin": ["LHR"],
                    "dest": ["JFK"],
                    "dates": {"searchDateType": "calendar", "departureDate": "2027-06-10"},
                }
            ],
            "options": {"cabin": "COACH"},
            "pax": {"adults": "1"},
        }
        url = _make_url(payload, path="/search")
        parsed = parse_itamatrix_url(url)

        self.assertTrue(parsed.is_calendar)
        self.assertEqual(parsed.search_url, "https://matrix.itasoftware.com/search")
        self.assertTrue(parsed.default_id.endswith("-cal"))

    def test_multi_city_url(self) -> None:
        payload = {
            "type": "multi-city",
            "slices": [
                {"origin": ["TPE"], "dest": ["NRT"], "dates": {"departureDate": "2027-04-01"}},
                {"origin": ["NRT"], "dest": ["SFO"], "dates": {"departureDate": "2027-04-05"}},
                {"origin": ["SFO"], "dest": ["TPE"], "dates": {"departureDate": "2027-04-20"}},
            ],
            "options": {"cabin": "COACH"},
            "pax": {"adults": "1"},
        }
        parsed = parse_itamatrix_url(_make_url(payload))
        self.assertEqual(parsed.trip_type, "multi-city")
        self.assertEqual(parsed.default_id, "tpe-nrt-tpe-2027-04-01-3legs")
        self.assertEqual(parsed.default_name, "TPE → NRT → SFO → TPE (2027-04-01)")

    def test_rejects_invalid_urls(self) -> None:
        bad_urls = [
            "",
            "https://example.com/flights?search=abc",
            "https://matrix.itasoftware.com/flights",
            "https://matrix.itasoftware.com/flights?search=not-base64!!!",
            _make_url({"type": "one-way", "slices": []}),
            "https://matrix.itasoftware.com/unknown?search=e30=",
        ]
        for bad in bad_urls:
            with self.subTest(bad=bad):
                with self.assertRaises(InvalidItaMatrixUrlError):
                    parse_itamatrix_url(bad)

    def test_is_route_expired(self) -> None:
        past = {"slices": [{"departure_date": "2026-01-10"}]}
        future = {"slices": [{"departure_date": "2027-03-31"}]}
        mixed = {"slices": [{"departure_date": "2026-01-10"}, {"departure_date": "2027-01-10"}]}
        today = date(2026, 12, 25)

        self.assertTrue(is_route_expired(past, today))
        self.assertFalse(is_route_expired(future, today))
        self.assertFalse(is_route_expired(mixed, today))


if __name__ == "__main__":
    unittest.main()
