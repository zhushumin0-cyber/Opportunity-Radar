from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from .config import Config
from .db import init_db, transaction, upsert_repository
from .scoring import refresh_scores


DEMO_REPOS = [
    (910001, "signal-labs/agent-observer", "Agent observability and evaluation toolkit", "Python", 1840, 132, 82, ["ai-agents", "observability", "evals"]),
    (910002, "local-stack/fast-inference", "Developer-first local LLM inference runtime", "Rust", 4210, 205, 164, ["llm", "inference", "developer-tools"]),
    (910003, "context-foundry/rag-pipeline", "Composable RAG data pipeline for production", "Python", 960, 76, 49, ["rag", "data-pipeline", "ai"]),
]


def seed_demo(config: Config) -> int:
    init_db(config.database_path)
    today = date.today()
    now = datetime.now(timezone.utc)
    with transaction(config.database_path) as conn:
        for idx, (github_id, name, desc, language, stars, forks, growth7, topics) in enumerate(DEMO_REPOS):
            created = now - timedelta(days=35 + idx * 8)
            repo = {
                "id": github_id,
                "full_name": name,
                "html_url": f"https://github.com/{name}",
                "description": desc,
                "language": language,
                "topics": topics,
                "license": {"spdx_id": "Apache-2.0"},
                "owner": {"type": "Organization"},
                "created_at": created.isoformat().replace("+00:00", "Z"),
                "pushed_at": (now - timedelta(days=idx)).isoformat().replace("+00:00", "Z"),
                "stargazers_count": stars,
                "forks_count": forks,
                "open_issues_count": 12 + idx,
            }
            repository_id = upsert_repository(
                conn, repo, json.dumps(["ai agent", "developer tools"]), json.dumps(topics), today.isoformat()
            )
            conn.execute(
                "INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?, ?, ?)",
                (repository_id, (today - timedelta(days=7)).isoformat(), stars - growth7, max(0, forks - 8), 10),
            )
            conn.execute(
                "INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?, ?, ?)",
                (repository_id, (today - timedelta(days=30)).isoformat(), max(0, stars - growth7 * 3), max(0, forks - 20), 8),
            )
        refresh_scores(conn, today)
    return len(DEMO_REPOS)

