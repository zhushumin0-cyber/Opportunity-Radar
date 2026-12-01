from __future__ import annotations

import json
import math
import sqlite3
from datetime import date, datetime, timezone

from .db import snapshot_at_or_before


def _growth_score(growth: int | None, cap: int) -> float:
    if growth is None or growth <= 0:
        return 0.0
    return min(1.0, math.log1p(growth) / math.log1p(cap))


def calculate_score(row: sqlite3.Row, growth_7d: int | None, growth_30d: int | None, today: date) -> float:
    created = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")).date()
    pushed_raw = row["pushed_at"] or row["created_at"]
    pushed = datetime.fromisoformat(pushed_raw.replace("Z", "+00:00")).date()
    age_days = max(1, (today - created).days)
    days_since_push = max(0, (today - pushed).days)
    velocity = row["current_stars"] / age_days
    keyword_count = len(json.loads(row["matched_keywords_json"] or "[]"))

    score = (
        35 * _growth_score(growth_7d, 500)
        + 20 * _growth_score(growth_30d, 2000)
        + 20 * min(1.0, math.log1p(velocity) / math.log1p(50))
        + 15 * max(0.0, 1 - days_since_push / 30)
        + 10 * min(1.0, keyword_count / 3)
    )
    return round(score, 2)


def refresh_scores(conn: sqlite3.Connection, today: date | None = None) -> None:
    today = today or datetime.now(timezone.utc).date()
    rows = conn.execute("SELECT * FROM repositories").fetchall()
    for row in rows:
        base_7 = snapshot_at_or_before(conn, row["id"], 7, today)
        base_30 = snapshot_at_or_before(conn, row["id"], 30, today)
        growth_7 = row["current_stars"] - base_7["stars"] if base_7 else None
        growth_30 = row["current_stars"] - base_30["stars"] if base_30 else None
        score = calculate_score(row, growth_7, growth_30, today)
        conn.execute(
            "UPDATE repositories SET growth_7d=?, growth_30d=?, trend_score=? WHERE id=?",
            (growth_7, growth_30, score, row["id"]),
        )

