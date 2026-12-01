from __future__ import annotations

import json
import tempfile
import types
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from radar.collector import collect_github
from radar.career import load_career_companies, load_career_jobs, seed_career_data
from radar.config import Config, GitHubConfig
from radar.db import connect, init_db, upsert_repository
from radar.demo import seed_demo
from radar.desktop import load_projects
from radar.market import collect_market, load_company_cards
from radar.scoring import refresh_scores
from radar.web import render_dashboard


class RadarTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "radar.db"
        self.config = replace(Config(), database_path=self.db)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_demo_is_deduplicated_and_scored(self) -> None:
        seed_demo(self.config)
        seed_demo(self.config)
        with connect(self.db) as conn:
            count = conn.execute("SELECT COUNT(*) FROM repositories").fetchone()[0]
            best = conn.execute("SELECT * FROM repositories ORDER BY trend_score DESC LIMIT 1").fetchone()
        self.assertEqual(count, 3)
        self.assertGreater(best["trend_score"], 0)
        self.assertIsNotNone(best["growth_7d"])

    def test_missing_history_is_null_not_zero(self) -> None:
        init_db(self.db)
        now = datetime.now(timezone.utc)
        repo = {"id": 1, "full_name": "a/b", "html_url": "https://github.com/a/b", "description": "x", "language": "Python", "topics": [], "license": None, "owner": {"type": "User"}, "created_at": (now-timedelta(days=2)).isoformat(), "pushed_at": now.isoformat(), "stargazers_count": 12, "forks_count": 1, "open_issues_count": 0}
        with connect(self.db) as conn:
            upsert_repository(conn, repo, json.dumps(["ai"]), "[]", date.today().isoformat())
            refresh_scores(conn)
            row = conn.execute("SELECT * FROM repositories").fetchone()
        self.assertIsNone(row["growth_7d"])

    def test_dashboard_renders(self) -> None:
        seed_demo(self.config)
        page = render_dashboard(self.db)
        self.assertIn("机会雷达", page)
        self.assertIn("signal-labs/agent-observer", page)
        self.assertIn("AI 智能体与任务自动化", page)
        self.assertIn("查看完整项目档案", page)
        self.assertIn("排名 #1", page)
        self.assertIn("趋势分", page)

    def test_desktop_project_loader(self) -> None:
        seed_demo(self.config)
        projects = load_projects(self.db)
        self.assertEqual(len(projects), 3)
        self.assertGreaterEqual(projects[0]["trend_score"], projects[-1]["trend_score"])

    def test_collection_deduplicates_keyword_results(self) -> None:
        now = datetime.now(timezone.utc)
        repo = {"id": 42, "full_name": "maker/tool", "html_url": "https://github.com/maker/tool", "description": "AI developer tool", "language": "Python", "topics": None, "license": None, "owner": {"type": "Organization"}, "created_at": (now-timedelta(days=3)).isoformat(), "pushed_at": now.isoformat(), "stargazers_count": 50, "forks_count": 4, "open_issues_count": 2}

        class FakeClient:
            rate_limit = types.SimpleNamespace(remaining=99)

            def search_repositories(self, query: str, limit: int) -> list[dict]:
                return [repo]

            def get_repository(self, full_name: str) -> dict:
                return repo

        config = replace(
            self.config,
            keywords=("ai", "developer tools"),
            github=GitHubConfig(discovery_days=1, max_results_per_keyword=5),
        )
        result = collect_github(config, FakeClient())
        second_result = collect_github(config, FakeClient())
        with connect(self.db) as conn:
            count = conn.execute("SELECT COUNT(*) FROM repositories").fetchone()[0]
            snapshots = conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
            matches = json.loads(conn.execute("SELECT matched_keywords_json FROM repositories").fetchone()[0])
        self.assertEqual(result["repositories"], 1)
        self.assertEqual(second_result["refreshed_existing"], 1)
        self.assertEqual(count, 1)
        self.assertEqual(snapshots, 1)
        self.assertEqual(matches, ["ai", "developer tools"])

    def test_market_company_seed_is_repeatable(self) -> None:
        market = {
            "enabled": True,
            "hacker_news": {"enabled": False},
            "gdelt": {"enabled": False},
            "sec": {"enabled": False},
            "official_feeds": [],
            "companies": [{
                "name": "Example AI", "name_zh": "示例智能", "domain": "example.ai",
                "region": "国内", "sector": "AI 应用", "stage": "早期",
                "aliases": ["ExampleAI"], "products": [["Example Copilot", "示例助手"]],
                "description_zh": "用于验证公司与产品去重。",
            }],
        }
        config = replace(self.config, market=market)
        collect_market(config)
        collect_market(config)
        companies = load_company_cards(self.db)
        with connect(self.db) as conn:
            product_count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
            snapshot_count = conn.execute("SELECT COUNT(*) FROM company_score_snapshots").fetchone()[0]
        self.assertEqual(len(companies), 1)
        self.assertEqual(companies[0]["name_zh"], "示例智能")
        self.assertEqual(product_count, 1)
        self.assertEqual(snapshot_count, 1)

    def test_career_seed_contains_evidence_and_is_repeatable(self) -> None:
        seed_career_data(self.db)
        seed_career_data(self.db)
        companies = load_career_companies(self.db)
        wing = next(row for row in companies if row["slug"] == "wing-assistant")
        jobs = load_career_jobs(self.db, wing["id"])
        self.assertEqual(len(companies), 15)
        self.assertEqual(wing["funding_stage"], "Seed")
        self.assertEqual(wing["evidence_grade"], "A")
        self.assertEqual(len(jobs), 1)
        self.assertIn("jobs.lever.co", jobs[0]["source_url"])


if __name__ == "__main__":
    unittest.main()

