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
        self.assertTrue(route["search_url"].startswith("https://matrix.itasoftware.com/flights?search="))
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
        self.assertIn("workflow_call", (REPO_ROOT / ".github" / "workflows" / "deploy-pages.yml").read_text(encoding="utf-8"))
        self.assertIn("uses: ./.github/workflows/deploy-pages.yml", scrape_yml)

        add_route_yml = (REPO_ROOT / ".github" / "workflows" / "add-route.yml").read_text(encoding="utf-8")
        self.assertIn("OWNER", add_route_yml)
        self.assertIn("COLLABORATOR", add_route_yml)
        # Ensure untrusted issue body is passed via env, not interpolated in shell commands.
        self.assertIn("ISSUE_BODY: ${{ github.event.issue.body }}", add_route_yml)
        self.assertIn("uses: ./.github/workflows/deploy-pages.yml", add_route_yml)


if __name__ == "__main__":
    unittest.main()
