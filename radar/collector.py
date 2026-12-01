from __future__ import annotations

import json
from datetime import date, timedelta

from .config import Config
from .db import begin_run, finish_run, init_db, transaction, upsert_repository
from .github import GitHubAPIError, GitHubClient
from .scoring import refresh_scores


def collect_github(config: Config, client: GitHubClient | None = None) -> dict[str, int | None]:
    init_db(config.database_path)
    client = client or GitHubClient(config.github)
    cutoff = (date.today() - timedelta(days=config.github.discovery_days)).isoformat()
    found: dict[int, tuple[dict, set[str]]] = {}

    with transaction(config.database_path) as conn:
        run_id = begin_run(conn, "github")
        tracked = conn.execute(
            """SELECT full_name, matched_keywords_json FROM repositories
               WHERE substr(created_at, 1, 10) < ?
               ORDER BY trend_score DESC LIMIT ?""",
            (cutoff, config.github.refresh_existing_limit),
        ).fetchall()

    try:
        refreshed_existing = 0
        refresh_failures = 0
        for tracked_repo in tracked:
            try:
                repo = client.get_repository(tracked_repo["full_name"])
            except GitHubAPIError:
                refresh_failures += 1
                continue
            matches = set(json.loads(tracked_repo["matched_keywords_json"] or "[]"))
            found[repo["id"]] = (repo, matches)
            refreshed_existing += 1

        for keyword in config.keywords:
            query = (
                f'"{keyword}" in:name,description,readme created:>={cutoff} '
                f"stars:>={config.github.min_stars} archived:false"
            )
            for repo in client.search_repositories(query, config.github.max_results_per_keyword):
                topics = {topic.lower() for topic in (repo.get("topics") or [])}
                if topics.intersection(topic.lower() for topic in config.excluded_topics):
                    continue
                if repo["id"] not in found:
                    found[repo["id"]] = (repo, set())
                found[repo["id"]][1].add(keyword)

        with transaction(config.database_path) as conn:
            for repo, matches in found.values():
                upsert_repository(
                    conn,
                    repo,
                    json.dumps(sorted(matches), ensure_ascii=False),
                    json.dumps(repo.get("topics") or [], ensure_ascii=False),
                )
            refresh_scores(conn)
            finish_run(conn, run_id, len(found))
    except Exception as exc:
        with transaction(config.database_path) as conn:
            finish_run(conn, run_id, len(found), str(exc))
        raise

    return {
        "repositories": len(found),
        "refreshed_existing": refreshed_existing,
        "refresh_failures": refresh_failures,
        "rate_limit_remaining": client.rate_limit.remaining,
    }

