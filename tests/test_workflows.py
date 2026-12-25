import json
import tempfile
import unittest
from pathlib import Path

from scraper.cli import build_site

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestRepoAndWorkflows(unittest.TestCase):
    def test_seeded_routes_json_is_valid(self) -> None:
        routes_file = REPO_ROOT / "data" / "routes.json"
        self.assertTrue(routes_file.is_file())
        doc = json.loads(routes_file.read_text(encoding="utf-8"))
        self.assertEqual(doc["version"], 1)
        self.assertGreaterEqual(len(doc["routes"]), 1)

        route = doc["routes"][0]
        self.assertEqual(route["id"], "rmq-tfu-2027-03-31")
        self.assertNotIn("solution", route["raw_search"])
        self.assertEqual(route["search_url"], "https://matrix.itasoftware.com/search")
        self.assertEqual(
            route["google_flights_url"],
            "https://www.google.com/travel/flights?q=Flights+to+TFU+from+RMQ+on+2027-03-31+oneway",
        )
        self.assertTrue((REPO_ROOT / "data" / "prices" / "rmq-tfu-2027-03-31.json").is_file())
        self.assertTrue((REPO_ROOT / "data" / "status.json").is_file())

    def test_build_site_contains_expected_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "_site"
            build_site(REPO_ROOT / "web", REPO_ROOT / "data", out)

            for rel in (
                "index.html",
                "styles.css",
                "app.js",
                "data/routes.json",
                "data/status.json",
                "data/prices/rmq-tfu-2027-03-31.json",
            ):
                self.assertTrue((out / rel).is_file(), f"Missing built file: {rel}")

    def test_workflows_and_instruction_files_exist(self) -> None:
        expected_files = (
            ".github/workflows/deploy-pages.yml",
            ".github/workflows/scrape.yml",
            ".github/workflows/add-route.yml",
            ".github/copilot-instructions.md",
            "AGENTS.md",
            "scripts/rpi_scrape.sh",
            "scripts/rpi_setup.sh",
            "scripts/ticket-scraper.service",
            "scripts/ticket-scraper.timer",
        )
        for rel in expected_files:
            self.assertTrue((REPO_ROOT / rel).is_file(), f"Missing expected file: {rel}")

        scrape_yml = (REPO_ROOT / ".github" / "workflows" / "scrape.yml").read_text(encoding="utf-8")
        deploy_yml = (REPO_ROOT / ".github" / "workflows" / "deploy-pages.yml").read_text(encoding="utf-8")
        add_route_yml = (REPO_ROOT / ".github" / "workflows" / "add-route.yml").read_text(encoding="utf-8")

        self.assertIn("workflow_call", deploy_yml)
        self.assertIn("uses: ./.github/workflows/deploy-pages.yml", scrape_yml)
        self.assertIn("uses: actions/upload-artifact@v7", scrape_yml)

        self.assertIn("OWNER", add_route_yml)
        self.assertIn("COLLABORATOR", add_route_yml)
        # Ensure untrusted issue body is passed via env, not interpolated in shell commands.
        self.assertIn("ISSUE_BODY: ${{ github.event.issue.body }}", add_route_yml)
        self.assertIn("uses: ./.github/workflows/deploy-pages.yml", add_route_yml)

        # Ensure all workflows use Node.js 24-compatible major action versions.
        self.assertIn("uses: actions/checkout@v6", deploy_yml)
        self.assertIn("uses: actions/setup-python@v6", deploy_yml)
        self.assertIn("uses: actions/configure-pages@v6", deploy_yml)
        self.assertIn("uses: actions/upload-pages-artifact@v5", deploy_yml)
        self.assertIn("uses: actions/deploy-pages@v5", deploy_yml)

        self.assertIn("uses: actions/checkout@v6", scrape_yml)
        self.assertIn("uses: actions/setup-python@v6", scrape_yml)

        self.assertIn("uses: actions/checkout@v6", add_route_yml)
        self.assertIn("uses: actions/setup-python@v6", add_route_yml)
        self.assertIn("uses: actions/github-script@v8", add_route_yml)

        all_yml = "\n".join((scrape_yml, deploy_yml, add_route_yml))
        self.assertNotIn("playwright", all_yml.lower())
        for deprecated in (
            "actions/checkout@v4",
            "actions/setup-python@v5",
            "actions/configure-pages@v5",
            "actions/upload-pages-artifact@v3",
            "actions/deploy-pages@v4",
            "actions/github-script@v7",
        ):
            self.assertNotIn(deprecated, all_yml)


if __name__ == "__main__":
    unittest.main()
