import json
import unittest

from scraper.parser import (
    detect_block_or_captcha,
    detect_no_flights_text,
    extract_json_objects_from_batch,
    parse_alkali_response,
    parse_dom_rows,
    parse_price_string,
)


class TestParser(unittest.TestCase):
    def test_parse_price_string_variants(self) -> None:
        cases = [
            ("TWD8,520", (8520.0, "TWD")),
            ("EUR450.50", (450.5, "EUR")),
            ("USD1,234.00", (1234.0, "USD")),
            ("NT$8,520", (8520.0, "TWD")),
            ("€450", (450.0, "EUR")),
            ("€450,50", (450.5, "EUR")),
            ("$320.99", (320.99, "USD")),
            ("£320", (320.0, "GBP")),
            ("1.234,56 EUR", (1234.56, "EUR")),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(parse_price_string(raw), expected)

    def test_parse_plain_json_solution_list(self) -> None:
        payload = {
            "solutionList": {
                "solutions": [
                    {
                        "displayTotal": "TWD9,800",
                        "itinerary": {
                            "carriers": [{"code": "CI", "shortName": "China Airlines"}],
                            "duration": 395,
                            "slices": [
                                {
                                    "departure": "2027-03-31T08:15",
                                    "arrival": "2027-03-31T14:50",
                                    "segments": [
                                        {"carrier": {"code": "CI"}, "flight": {"carrier": "CI", "number": "501"}},
                                        {"carrier": {"code": "CA"}, "flight": {"carrier": "CA", "number": "410"}},
                                    ],
                                }
                            ],
                        },
                    },
                    {
                        "displayTotal": "TWD7,250",
                        "itinerary": {
                            "carriers": [{"code": "BR", "shortName": "EVA Air"}],
                            "duration": 210,
                            "slices": [
                                {
                                    "departure": "2027-03-31T10:00",
                                    "arrival": "2027-03-31T13:30",
                                    "segments": [
                                        {"carrier": {"code": "BR"}, "flight": {"carrier": "BR", "number": "765"}},
                                    ],
                                }
                            ],
                        },
                    },
                ]
            }
        }
        result = parse_alkali_response(json.dumps(payload))
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["min_price"], 7250.0)
        self.assertEqual(result["currency"], "TWD")
        self.assertEqual(result["display_total"], "TWD7,250")
        self.assertEqual(result["solution_count"], 2)
        self.assertEqual(result["capture_method"], "network")
        self.assertEqual(result["cheapest"]["carriers"], ["BR"])
        self.assertEqual(result["cheapest"]["stops"], 0)
        self.assertEqual(result["cheapest"]["flight_numbers"], ["BR765"])
        self.assertEqual(result["top_itineraries"][1]["stops"], 1)

    def test_parse_multipart_mixed_batch_response(self) -> None:
        inner_json = json.dumps(
            {
                "solutionList": {
                    "solutions": [
                        {"displayTotal": "EUR412.00", "itinerary": {"duration": 185, "slices": []}},
                    ]
                }
            }
        )
        batch_body = (
            "--batch_abc123\r\n"
            "Content-Type: application/http\r\n\r\n"
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{inner_json}\r\n"
            "--batch_abc123--\r\n"
        )
        objs = extract_json_objects_from_batch(batch_body)
        self.assertEqual(len(objs), 1)

        result = parse_alkali_response(batch_body)
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result["min_price"], 412.0)
        self.assertEqual(result["currency"], "EUR")

    def test_parse_empty_solution_list_returns_no_flights(self) -> None:
        body = json.dumps({"solutionList": {"solutions": []}})
        result = parse_alkali_response(body)
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result["status"], "no_flights")
        self.assertEqual(result["solution_count"], 0)

    def test_parse_dom_rows_fallback(self) -> None:
        rows = [
            "TWD9,400  BR 765  10:00  13:30  3h 30m  Nonstop",
            "TWD8,100  CI 501  08:15  15:00  6h 45m  1 stop",
        ]
        result = parse_dom_rows(rows)
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result["capture_method"], "dom")
        self.assertEqual(result["min_price"], 8100.0)
        self.assertEqual(result["currency"], "TWD")
        self.assertEqual(result["cheapest"]["stops"], 1)

    def test_parse_real_alkali_slice_flights_and_duration(self) -> None:
        payload = {
            "solutionList": {
                "solutions": [
                    {
                        "displayTotal": "TWD8600",
                        "itinerary": {
                            "ext": {
                                "dominantCarrier": {"code": "MU", "shortName": "China Eastern"}
                            },
                            "slices": [
                                {
                                    "departure": "2027-03-31T19:10+08:00",
                                    "arrival": "2027-03-31T22:30+08:00",
                                    "flights": ["MU828"],
                                    "segments": [{"pricings": [{"paxCount": 1}]}],
                                    "duration": 200,
                                }
                            ],
                        },
                    }
                ]
            }
        }
        result = parse_alkali_response(json.dumps(payload))
        self.assertIsNotNone(result)
        assert result is not None
        cheapest = result["cheapest"]
        self.assertEqual(cheapest["flight_numbers"], ["MU828"])
        self.assertEqual(cheapest["stops"], 0)
        self.assertEqual(cheapest["duration_minutes"], 200)
        self.assertEqual(cheapest["carriers"], ["MU"])
        self.assertEqual(cheapest["carrier_names"], ["China Eastern"])

    def test_detect_block_or_captcha(self) -> None:
        self.assertIsNotNone(
            detect_block_or_captcha("https://www.google.com/sorry/index", "")
        )
        self.assertIsNotNone(
            detect_block_or_captcha(
                "https://matrix.itasoftware.com/flights",
                "Our systems have detected unusual traffic from your computer network.",
            )
        )
        self.assertIsNone(
            detect_block_or_captcha(
                "https://matrix.itasoftware.com/flights",
                "Showing 25 matching flights from RMQ to TFU",
            )
        )
        self.assertTrue(detect_no_flights_text("No flights found for your search."))


if __name__ == "__main__":
    unittest.main()
