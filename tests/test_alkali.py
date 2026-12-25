import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from scraper.alkali import (
    ScrapeBlockedError,
    build_alkali_search_payload,
    build_multipart_batch_request,
    reset_api_key_cache,
    resolve_api_key,
    scrape_route,
)

LIVE_RMQ_TFU_RESPONSE = json.dumps(
    {
        "currencyNotice": {"ext": {}},
        "solutionCount": 1,
        "solutionSet": "testSet",
        "session": "testSession",
        "solutionList": {
            "solutions": [
                {
                    "ext": {
                        "price": "TWD8600",
                        "pricePerMile": "TWD8",
                        "totalPrice": "TWD8600",
                    },
                    "itinerary": {
                        "ext": {
                            "dominantCarrier": {"code": "MU", "shortName": "China Eastern"}
                        },
                        "slices": [
                            {
                                "origin": {"code": "RMQ", "name": "Taichung Cingcyuangang"},
                                "destination": {"code": "TFU", "name": "Chengdu Tianfu International"},
                                "arrival": "2027-03-31T22:30+08:00",
                                "departure": "2027-03-31T19:10+08:00",
                                "flights": ["MU828"],
                                "cabins": ["COACH"],
                                "segments": [{"pricings": [{"paxCount": 1}]}],
                                "duration": 200,
                            }
                        ],
                        "carriers": [{"code": "MU", "shortName": "China Eastern"}],
                        "singleCarrier": {"code": "MU", "shortName": "China Eastern"},
                        "distance": {"units": "MI", "value": 1075},
                    },
                    "displayTotal": "TWD8600",
                    "id": "8GKdTtxqBQDQUcK9oaKMAC001",
                    "passengerCount": 1,
                }
            ]
        },
    }
)


class TestAlkaliClient(unittest.TestCase):
    def setUp(self) -> None:
        reset_api_key_cache()

    def tearDown(self) -> None:
        reset_api_key_cache()

    def test_build_payload_one_way_without_internal_user(self) -> None:
        route = {
            "id": "rmq-tfu-2027-03-31",
            "raw_search": {
                "type": "one-way",
                "slices": [
                    {
                        "origin": ["RMQ"],
                        "dest": ["TFU"],
                        "dates": {
                            "searchDateType": "specific",
                            "departureDate": "2027-03-31",
                            "departureDateType": "depart",
                            "departureDateModifier": "0",
                            "departureDatePreferredTimes": [],
                        },
                    }
                ],
                "options": {
                    "cabin": "PREMIUM_COACH",
                    "stops": "-1",
                    "extraStops": "1",
                    "allowAirportChanges": "true",
                    "showOnlyAvailable": "true",
                },
                "pax": {"adults": "1"},
            },
        }
        payload = build_alkali_search_payload(route)
        inputs = payload["inputs"]

        self.assertNotIn("internalUser", inputs)
        self.assertEqual(inputs["cabin"], "PREMIUM-COACH")
        self.assertEqual(inputs["pax"], {"adults": 1})
        self.assertEqual(inputs["maxLegsRelativeToMin"], 1)
        self.assertTrue(inputs["changeOfAirport"])
        self.assertTrue(inputs["checkAvailability"])
        self.assertEqual(inputs["slices"][0]["origins"], ["RMQ"])
        self.assertEqual(inputs["slices"][0]["destinations"], ["TFU"])
        self.assertEqual(inputs["slices"][0]["date"], "2027-03-31")
        self.assertFalse(inputs["slices"][0]["isArrivalDate"])

    def test_build_payload_round_trip_and_nonstop(self) -> None:
        route = {
            "id": "ams-tpe-rt",
            "raw_search": {
                "type": "round-trip",
                "slices": [
                    {"origin": ["AMS"], "dest": ["TPE"], "dates": {"departureDate": "2027-05-01"}},
                    {"origin": ["TPE"], "dest": ["AMS"], "dates": {"departureDate": "2027-05-15"}},
                ],
                "options": {"cabin": "BUSINESS", "stops": "0", "currency": "EUR"},
                "pax": {"adults": "2", "children": "1"},
            },
        }
        inputs = build_alkali_search_payload(route)["inputs"]
        self.assertEqual(len(inputs["slices"]), 2)
        self.assertEqual(inputs["maxLegsRelativeToMin"], 0)
        self.assertEqual(inputs["currency"], "EUR")
        self.assertEqual(inputs["pax"], {"adults": 2, "children": 1})

    def test_build_multipart_batch_request(self) -> None:
        body = build_multipart_batch_request(
            {"hello": "world"}, "AIza" + "A" * 35, "batch123"
        ).decode("utf-8")
        self.assertIn("--batch123\r\n", body)
        self.assertIn(f"POST /v1/search?key=AIza{'A' * 35}&alt=json\r\n", body)
        self.assertIn("x-alkali-application-key: applications/matrix\r\n", body)
        self.assertIn('{"hello":"world"}\r\n', body)
        self.assertTrue(body.endswith("--batch123--\r\n"))

    def test_resolve_api_key_env_override_and_live_js_fetch(self) -> None:
        fake_key = "AIzaSy" + "B" * 33
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ITAMATRIX_API_KEY": fake_key, "ITAMATRIX_CACHE_DIR": tmp}):
                self.assertEqual(resolve_api_key(), fake_key)

            reset_api_key_cache()
            html = '<script src="//www.gstatic.com/alkali/testbundle.js"></script>'
            js = f'applicationTitle:"Matrix",environmentConfiguration:{{vsa:(j6.matrix="{fake_key}",j6)}}'

            with patch.dict(os.environ, {"ITAMATRIX_API_KEY": "", "ITAMATRIX_CACHE_DIR": tmp}):
                with patch("scraper.alkali._http_get_text", side_effect=[html, js]) as mock_get:
                    self.assertEqual(resolve_api_key(), fake_key)
                    self.assertEqual(mock_get.call_count, 2)
                    # Second call hits in-process cache.
                    self.assertEqual(resolve_api_key(), fake_key)
                    self.assertEqual(mock_get.call_count, 2)

    def test_scrape_route_parses_live_mu828_multipart_response(self) -> None:
        fake_key = "AIzaSy" + "C" * 33
        multipart_resp = (
            "--batch_r\r\n"
            "Content-Type: application/http\r\n\r\n"
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{LIVE_RMQ_TFU_RESPONSE}\r\n"
            "--batch_r--\r\n"
        ).encode("utf-8")

        mock_resp = MagicMock()
        mock_resp.read.return_value = multipart_resp
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = False

        route = {
            "id": "rmq-tfu-2027-03-31",
            "slices": [{"origin": ["RMQ"], "dest": ["TFU"], "departure_date": "2027-03-31"}],
            "cabin": "COACH",
            "adults": 1,
        }
        with patch.dict(os.environ, {"ITAMATRIX_API_KEY": fake_key}):
            with patch("urllib.request.urlopen", return_value=mock_resp):
                result = scrape_route(route)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["min_price"], 8600.0)
        self.assertEqual(result["currency"], "TWD")
        self.assertEqual(result["display_total"], "TWD8600")
        self.assertEqual(result["cheapest"]["flight_numbers"], ["MU828"])
        self.assertEqual(result["cheapest"]["carriers"], ["MU"])
        self.assertEqual(result["cheapest"]["carrier_names"], ["China Eastern"])
        self.assertEqual(result["cheapest"]["duration_minutes"], 200)
        self.assertEqual(result["cheapest"]["stops"], 0)

    def test_scrape_route_raises_blocked_on_429(self) -> None:
        fake_key = "AIzaSy" + "D" * 33
        route = {
            "id": "rmq-tfu-2027-03-31",
            "slices": [{"origin": ["RMQ"], "dest": ["TFU"], "departure_date": "2027-03-31"}],
        }
        err = urllib.error.HTTPError(
            url="https://content-alkalimatrix-pa.googleapis.com/batch",
            code=429,
            msg="Too Many Requests",
            hdrs=None,
            fp=io.BytesIO(b"rate limited"),
        )
        with patch.dict(os.environ, {"ITAMATRIX_API_KEY": fake_key}):
            with patch("urllib.request.urlopen", side_effect=err):
                with self.assertRaises(ScrapeBlockedError):
                    scrape_route(route)


if __name__ == "__main__":
    unittest.main()
