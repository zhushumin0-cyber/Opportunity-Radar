from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import connect, init_db, transaction


DATA_PATH = Path(__file__).with_name("career_data.json")
TARGET_TITLES = ("product manager", "founding pm", "product lead", "head of product", "产品经理", "产品负责人")


def _fit_score(company: dict[str, Any]) -> float:
    grade = {"A": 35, "B": 20, "C": 8}.get(company.get("evidence_grade"), 0)
    mode = company.get("work_mode", "")
    location = 22 if mode in {"深圳本地", "中国远程"} else 8 if "远程" in mode else 0
    stage = company.get("funding_stage", "").lower()
    early = 20 if any(x in stage for x in ("seed", "pre-a", "series a", "a轮", "天使")) and "b轮" not in stage else 0
    jobs = company.get("jobs", [])
    target = 23 if any(
        any(term in job.get("title", "").lower() for term in TARGET_TITLES)
        and "未发现" not in job.get("title", "")
        and "观察" not in job.get("status", "")
        for job in jobs
    ) else 0
    mismatch = 25 if any(x in stage for x in ("b轮", "不适用", "成熟")) else 0
    return max(0.0, min(100.0, grade + location + early + target - mismatch))


def seed_career_data(database_path: str | Path, data_path: str | Path = DATA_PATH) -> int:
    init_db(database_path)
    companies = json.loads(Path(data_path).read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc).isoformat()
    fields = (
        "slug", "name", "name_zh", "website", "location", "work_mode", "remote_scope",
        "funding_stage", "funding_amount", "funding_date", "funding_source", "funding_source_url",
        "founders", "core_product", "differentiation", "growth_signals", "risks", "recommendation",
        "evidence_grade", "verification_status", "verified_at",
    )
    with transaction(database_path) as conn:
        for item in companies:
            values = [item.get(field) for field in fields]
            conn.execute(
                f"""INSERT INTO career_companies({','.join(fields)},fit_score,updated_at)
                    VALUES({','.join('?' for _ in fields)},?,?)
                    ON CONFLICT(slug) DO UPDATE SET
                    {','.join(f'{field}=excluded.{field}' for field in fields[1:])},
                    fit_score=excluded.fit_score,updated_at=excluded.updated_at""",
                (*values, _fit_score(item), now),
            )
            company_id = int(conn.execute("SELECT id FROM career_companies WHERE slug=?", (item["slug"],)).fetchone()[0])
            conn.execute("DELETE FROM career_jobs WHERE company_id=?", (company_id,))
            for job in item.get("jobs", []):
                conn.execute(
                    """INSERT INTO career_jobs(company_id,title,location,remote_scope,source_url,source_name,source_type,status,verified_at)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (company_id, job["title"], job.get("location"), job.get("remote_scope"), job["source_url"],
                     job.get("source_name"), job.get("source_type", "third_party"), job.get("status", "待核实"),
                     job.get("verified_at")),
                )
    return len(companies)


def load_career_companies(database_path: str | Path) -> list[dict[str, Any]]:
    with connect(database_path) as conn:
        rows = conn.execute(
            """SELECT c.*,
                (SELECT COUNT(*) FROM career_jobs j WHERE j.company_id=c.id) job_count,
                (SELECT j.title FROM career_jobs j WHERE j.company_id=c.id ORDER BY j.id LIMIT 1) primary_job
               FROM career_companies c ORDER BY c.fit_score DESC,c.evidence_grade,c.name"""
        ).fetchall()
    return [dict(row) for row in rows]


def load_career_jobs(database_path: str | Path, company_id: int) -> list[dict[str, Any]]:
    with connect(database_path) as conn:
        rows = conn.execute("SELECT * FROM career_jobs WHERE company_id=? ORDER BY id", (company_id,)).fetchall()
    return [dict(row) for row in rows]
