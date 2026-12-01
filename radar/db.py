from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS repositories (
    id INTEGER PRIMARY KEY,
    github_id INTEGER NOT NULL UNIQUE,
    full_name TEXT NOT NULL UNIQUE,
    html_url TEXT NOT NULL,
    description TEXT,
    language TEXT,
    topics_json TEXT NOT NULL DEFAULT '[]',
    license TEXT,
    owner_type TEXT,
    created_at TEXT NOT NULL,
    pushed_at TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_stars INTEGER NOT NULL DEFAULT 0,
    current_forks INTEGER NOT NULL DEFAULT 0,
    open_issues INTEGER NOT NULL DEFAULT 0,
    growth_7d INTEGER,
    growth_30d INTEGER,
    trend_score REAL NOT NULL DEFAULT 0,
    matched_keywords_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS snapshots (
    repository_id INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    snapshot_date TEXT NOT NULL,
    stars INTEGER NOT NULL,
    forks INTEGER NOT NULL,
    open_issues INTEGER NOT NULL,
    PRIMARY KEY (repository_id, snapshot_date)
);

CREATE TABLE IF NOT EXISTS collection_runs (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    discovered_count INTEGER NOT NULL DEFAULT 0,
    error TEXT
);

CREATE INDEX IF NOT EXISTS idx_repositories_score ON repositories(trend_score DESC);
CREATE INDEX IF NOT EXISTS idx_snapshots_date ON snapshots(snapshot_date);

CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY,
    canonical_domain TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    name_zh TEXT,
    region TEXT NOT NULL DEFAULT '全球',
    sector TEXT,
    stage TEXT,
    website TEXT,
    description_zh TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    heat_score REAL NOT NULL DEFAULT 0,
    confidence_score REAL NOT NULL DEFAULT 0,
    signal_count_7d INTEGER NOT NULL DEFAULT 0,
    signal_count_30d INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    name_zh TEXT,
    website TEXT,
    category TEXT,
    description_zh TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    UNIQUE(company_id, name)
);

CREATE TABLE IF NOT EXISTS company_aliases (
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    alias TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY(company_id, alias)
);

CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY,
    fingerprint TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    source_url TEXT NOT NULL,
    title TEXT NOT NULL,
    title_zh TEXT,
    published_at TEXT NOT NULL,
    signal_type TEXT NOT NULL,
    region TEXT,
    summary_zh TEXT,
    engagement REAL NOT NULL DEFAULT 0,
    raw_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS signal_companies (
    signal_id INTEGER NOT NULL REFERENCES signals(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    product_id INTEGER REFERENCES products(id) ON DELETE SET NULL,
    match_reason TEXT,
    PRIMARY KEY(signal_id, company_id)
);

CREATE TABLE IF NOT EXISTS company_repositories (
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    repository_id INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    confidence REAL NOT NULL DEFAULT 0,
    PRIMARY KEY(company_id, repository_id)
);

CREATE TABLE IF NOT EXISTS company_score_snapshots (
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    snapshot_date TEXT NOT NULL,
    heat_score REAL NOT NULL,
    confidence_score REAL NOT NULL,
    signal_count_7d INTEGER NOT NULL,
    signal_count_30d INTEGER NOT NULL,
    PRIMARY KEY(company_id, snapshot_date)
);

CREATE INDEX IF NOT EXISTS idx_companies_heat ON companies(heat_score DESC);
CREATE INDEX IF NOT EXISTS idx_signals_published ON signals(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_signal_companies_company ON signal_companies(company_id);

CREATE TABLE IF NOT EXISTS career_companies (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    name_zh TEXT,
    website TEXT,
    location TEXT,
    work_mode TEXT NOT NULL DEFAULT '待核实',
    remote_scope TEXT,
    funding_stage TEXT NOT NULL DEFAULT '待核实',
    funding_amount TEXT,
    funding_date TEXT,
    funding_source TEXT,
    funding_source_url TEXT,
    founders TEXT,
    core_product TEXT,
    differentiation TEXT,
    growth_signals TEXT,
    risks TEXT,
    recommendation TEXT,
    evidence_grade TEXT NOT NULL DEFAULT 'C',
    verification_status TEXT NOT NULL DEFAULT '待核实',
    verified_at TEXT,
    fit_score REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS career_jobs (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES career_companies(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    location TEXT,
    remote_scope TEXT,
    source_url TEXT NOT NULL,
    source_name TEXT,
    source_type TEXT NOT NULL DEFAULT 'third_party',
    status TEXT NOT NULL DEFAULT '待核实',
    verified_at TEXT,
    UNIQUE(company_id, title, source_url)
);

CREATE INDEX IF NOT EXISTS idx_career_fit ON career_companies(fit_score DESC);
CREATE INDEX IF NOT EXISTS idx_career_jobs_company ON career_jobs(company_id);
"""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ClosingConnection(sqlite3.Connection):
    """A sqlite connection whose context manager also releases the file handle."""

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        try:
            return bool(super().__exit__(exc_type, exc, traceback))
        finally:
            self.close()


def connect(path: str | Path) -> sqlite3.Connection:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, factory=ClosingConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(path: str | Path) -> None:
    with connect(path) as conn:
        conn.executescript(SCHEMA)


@contextmanager
def transaction(path: str | Path) -> Iterator[sqlite3.Connection]:
    conn = connect(path)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def begin_run(conn: sqlite3.Connection, source: str) -> int:
    now = utc_now().isoformat()
    conn.execute(
        """UPDATE collection_runs
           SET finished_at=?, status='failed', error='Previous process ended before collection completed'
           WHERE status='running'""",
        (now,),
    )
    cur = conn.execute(
        "INSERT INTO collection_runs(started_at, source, status) VALUES (?, ?, 'running')",
        (now, source),
    )
    return int(cur.lastrowid)


def finish_run(conn: sqlite3.Connection, run_id: int, count: int, error: str | None = None) -> None:
    conn.execute(
        "UPDATE collection_runs SET finished_at=?, status=?, discovered_count=?, error=? WHERE id=?",
        (utc_now().isoformat(), "failed" if error else "complete", count, error, run_id),
    )


def upsert_repository(
    conn: sqlite3.Connection,
    repo: dict[str, Any],
    matched_keywords_json: str,
    topics_json: str,
    snapshot_date: str | None = None,
) -> int:
    now = utc_now().isoformat()
    conn.execute(
        """
        INSERT INTO repositories (
            github_id, full_name, html_url, description, language, topics_json, license,
            owner_type, created_at, pushed_at, first_seen_at, last_seen_at, current_stars,
            current_forks, open_issues, matched_keywords_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(github_id) DO UPDATE SET
            full_name=excluded.full_name, html_url=excluded.html_url,
            description=excluded.description, language=excluded.language,
            topics_json=excluded.topics_json, license=excluded.license,
            owner_type=excluded.owner_type, pushed_at=excluded.pushed_at,
            last_seen_at=excluded.last_seen_at, current_stars=excluded.current_stars,
            current_forks=excluded.current_forks, open_issues=excluded.open_issues,
            matched_keywords_json=excluded.matched_keywords_json
        """,
        (
            repo["id"], repo["full_name"], repo["html_url"], repo.get("description"),
            repo.get("language"), topics_json,
            (repo.get("license") or {}).get("spdx_id"),
            (repo.get("owner") or {}).get("type"), repo["created_at"], repo.get("pushed_at"),
            now, now, repo.get("stargazers_count", 0), repo.get("forks_count", 0),
            repo.get("open_issues_count", 0), matched_keywords_json,
        ),
    )
    row = conn.execute("SELECT id FROM repositories WHERE github_id=?", (repo["id"],)).fetchone()
    repository_id = int(row["id"])
    conn.execute(
        """
        INSERT INTO snapshots(repository_id, snapshot_date, stars, forks, open_issues)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(repository_id, snapshot_date) DO UPDATE SET
            stars=excluded.stars, forks=excluded.forks, open_issues=excluded.open_issues
        """,
        (
            repository_id, snapshot_date or date.today().isoformat(),
            repo.get("stargazers_count", 0), repo.get("forks_count", 0),
            repo.get("open_issues_count", 0),
        ),
    )
    return repository_id


def snapshot_at_or_before(conn: sqlite3.Connection, repository_id: int, days: int, today: date) -> sqlite3.Row | None:
    target = (today - timedelta(days=days)).isoformat()
    return conn.execute(
        """SELECT * FROM snapshots WHERE repository_id=? AND snapshot_date<=?
           ORDER BY snapshot_date DESC LIMIT 1""",
        (repository_id, target),
    ).fetchone()

