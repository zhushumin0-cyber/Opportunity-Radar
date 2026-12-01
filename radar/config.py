from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class GitHubConfig:
    token_env: str = "GITHUB_TOKEN"
    discovery_days: int = 45
    min_stars: int = 10
    max_results_per_keyword: int = 20
    refresh_existing_limit: int = 40
    request_timeout_seconds: int = 20


@dataclass(frozen=True)
class DashboardConfig:
    host: str = "127.0.0.1"
    port: int = 8787
    page_size: int = 100


@dataclass(frozen=True)
class Config:
    database_path: Path = Path("data/radar.db")
    github: GitHubConfig = field(default_factory=GitHubConfig)
    dashboard: DashboardConfig = field(default_factory=DashboardConfig)
    keywords: tuple[str, ...] = ()
    excluded_topics: tuple[str, ...] = ()
    sources: dict[str, Any] = field(default_factory=dict)
    market: dict[str, Any] = field(default_factory=dict)


def load_config(path: str | Path = "config.json") -> Config:
    config_path = Path(path)
    if not config_path.exists():
        example = Path("config.example.json")
        if example.exists():
            config_path = example
        else:
            raise FileNotFoundError("config.json not found; copy config.example.json first")

    raw = json.loads(config_path.read_text(encoding="utf-8"))
    github = GitHubConfig(**raw.get("github", {}))
    dashboard = DashboardConfig(**raw.get("dashboard", {}))
    database_path = Path(raw.get("database_path", "data/radar.db"))
    return Config(
        database_path=database_path,
        github=github,
        dashboard=dashboard,
        keywords=tuple(raw.get("keywords", [])),
        excluded_topics=tuple(raw.get("excluded_topics", [])),
        sources=raw.get("sources", {}),
        market=raw.get("market", {}),
    )

