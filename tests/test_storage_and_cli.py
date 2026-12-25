import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scraper.cli import main
from scraper.storage import (
    has_successful_scrape_today,
    load_price_history,
    load_routes,
    load_status,
    record_price_entry,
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


class TestStorageAndCli(unittest.TestCase):
    def test_add_list_toggle_remove_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"

            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["add", USER_RMQ_TFU_URL, "--data-dir", str(data_dir)])
            self.assertEqual(code, 0)
            self.assertIn("rmq-tfu-2027-03-31", buf.getvalue())

            routes = load_routes(data_dir)["routes"]
            self.assertEqual(len(routes), 1)
            self.assertEqual(routes[0]["id"], "rmq-tfu-2027-03-31")

            # Duplicate add should not create a second entry.
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["add", USER_RMQ_TFU_URL, "--data-dir", str(data_dir)])
            self.assertEqual(code, 0)
            self.assertEqual(len(load_routes(data_dir)["routes"]), 1)

            # Toggle disable / enable.
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["toggle", "rmq-tfu-2027-03-31", "--disable", "--data-dir", str(data_dir)]), 0)
            self.assertFalse(load_routes(data_dir)["routes"][0]["enabled"])
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["toggle", "rmq-tfu-2027-03-31", "--enable", "--data-dir", str(data_dir)]), 0)
            self.assertTrue(load_routes(data_dir)["routes"][0]["enabled"])

            # List output includes route ID.
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(main(["list", "--data-dir", str(data_dir)]), 0)
            self.assertIn("rmq-tfu-2027-03-31", buf.getvalue())

            # Remove with --delete-history.
            with redirect_stdout(io.StringIO()):
                self.assertEqual(
                    main(["remove", "rmq-tfu-2027-03-31", "--delete-history", "--data-dir", str(data_dir)]),
                    0,
                )
            self.assertEqual(load_routes(data_dir)["routes"], [])
            self.assertFalse((data_dir / "prices" / "rmq-tfu-2027-03-31.json").exists())

    def test_record_price_entry_respects_ok_and_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            rid = "rmq-tfu-2027-03-31"

            # First write: error entry.
            self.assertTrue(
                record_price_entry(data_dir, rid, {"date": "2026-12-25", "status": "error"})
            )
            self.assertFalse(has_successful_scrape_today(data_dir, rid, "2026-12-25"))

            # Error entry gets replaced by ok entry without --force.
            self.assertTrue(
                record_price_entry(
                    data_dir,
                    rid,
                    {
                        "date": "2026-12-25",
                        "status": "ok",
                        "min_price": 8000.0,
                        "currency": "TWD",
                        "display_total": "TWD8,000",
                    },
                )
            )
            self.assertTrue(has_successful_scrape_today(data_dir, rid, "2026-12-25"))

            # Subsequent write on same day is ignored unless force=True.
            self.assertFalse(
                record_price_entry(
                    data_dir,
                    rid,
                    {
                        "date": "2026-12-25",
                        "status": "ok",
                        "min_price": 7500.0,
                        "currency": "TWD",
                        "display_total": "TWD7,500",
                    },
                )
            )
            self.assertEqual(load_price_history(data_dir, rid)["entries"][0]["min_price"], 8000.0)

            # force=True replaces today's ok entry.
            self.assertTrue(
                record_price_entry(
                    data_dir,
                    rid,
                    {
                        "date": "2026-12-25",
                        "status": "ok",
                        "min_price": 7500.0,
                        "currency": "TWD",
                        "display_total": "TWD7,500",
                    },
                    force=True,
                )
            )
            self.assertEqual(load_price_history(data_dir, rid)["entries"][0]["min_price"], 7500.0)

    def test_run_only_if_missing_today_skips_existing_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            with redirect_stdout(io.StringIO()):
                main(["add", USER_RMQ_TFU_URL, "--data-dir", str(data_dir)])

            fake_result = {
                "status": "ok",
                "currency": "TWD",
                "min_price": 8200.0,
                "display_total": "TWD8,200",
                "solution_count": 3,
                "cheapest": {"price": 8200.0, "currency": "TWD", "stops": 0, "carriers": ["BR"]},
                "top_itineraries": [],
                "capture_method": "network",
            }
            with patch("scraper.cli.scrape_route", return_value=fake_result) as mock_scrape:
                with redirect_stdout(io.StringIO()):
                    code = main(["run", "--source", "github-actions", "--data-dir", str(data_dir)])
                self.assertEqual(code, 0)
                self.assertEqual(mock_scrape.call_count, 1)

                # Raspberry Pi fallback with --only-if-missing-today should skip it.
                with redirect_stdout(io.StringIO()):
                    code2 = main(
                        [
                            "run",
                            "--source",
                            "raspberry-pi",
                            "--only-if-missing-today",
                            "--data-dir",
                            str(data_dir),
                        ]
                    )
                self.assertEqual(code2, 0)
                self.assertEqual(mock_scrape.call_count, 1)

            status = load_status(data_dir)
            self.assertEqual(status["last_source"], "raspberry-pi")
            self.assertEqual(status["summary"]["skipped"], 1)


if __name__ == "__main__":
    unittest.main()
