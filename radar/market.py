from __future__ import annotations

import hashlib
import json
import math
import os
import re
import ssl
import subprocess
from email.utils import parsedate_to_datetime
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import Config
from .db import begin_run, connect, finish_run, init_db, transaction, utc_now
from .github import _trusted_ssl_context


@dataclass
class MarketSignal:
    fingerprint: str
    source: str
    source_url: str
    title: str
    published_at: str
    signal_type: str
    region: str
    summary_zh: str
    engagement: float
    raw: dict[str, Any]
    company_domains: list[str]
    product_names: list[str]


class PublicHttpClient:
    def __init__(self, timeout: int = 20):
        self.timeout = timeout
        self.ssl_context = _trusted_ssl_context()
        self.use_windows_curl = False

    def get_text(self, url: str, headers: dict[str, str] | None = None) -> str:
        headers = {"User-Agent": "opportunity-radar/0.2 research@example.invalid", **(headers or {})}
        if self.use_windows_curl and os.name == "nt":
            return self._curl(url, headers)
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout, context=self.ssl_context) as response:
                return response.read().decode("utf-8", errors="replace")
        except urllib.error.URLError as exc:
            if os.name == "nt" and "CERTIFICATE_VERIFY_FAILED" in str(exc.reason):
                self.use_windows_curl = True
                return self._curl(url, headers)
            raise RuntimeError(f"无法访问公开数据源：{exc.reason}") from exc

    def get_json(self, url: str, headers: dict[str, str] | None = None) -> Any:
        return json.loads(self.get_text(url, headers))

    def _curl(self, url: str, headers: dict[str, str]) -> str:
        config_input = "\n".join(
            f"header = {json.dumps(f'{name}: {value}')}" for name, value in headers.items()
        ) + "\n"
        marker = "\n__RADAR_HTTP_META__"
        command = [
            "curl.exe", "--silent", "--show-error", "--location",
            "--max-time", str(self.timeout), "--config", "-",
            "--write-out", marker + "%{http_code}", url,
        ]
        result = subprocess.run(
            command,
            input=config_input,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=self.timeout + 5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        if marker not in result.stdout:
            raise RuntimeError(result.stderr.strip() or "公开数据源没有返回有效响应")
        body, status_text = result.stdout.rsplit(marker, 1)
        status = int(status_text or 0)
        if status >= 400 or status == 0:
            raise RuntimeError(f"公开数据源返回 HTTP {status}")
        return body


def _domain(value: str) -> str:
    parsed = urllib.parse.urlparse(value if "://" in value else f"https://{value}")
    return (parsed.hostname or "").lower().removeprefix("www.")


def _fingerprint(source: str, identity: str) -> str:
    return hashlib.sha256(f"{source}|{identity}".encode("utf-8")).hexdigest()


def _signal_type(title: str, default: str = "news") -> str:
    lower = title.lower()
    rules = (
        (("raises", "funding", "融资", "领投", "估值"), "funding"),
        (("launch", "introducing", "发布", "上线", "新品"), "product_launch"),
        (("acquire", "acquisition", "merger", "收购", "并购"), "m_and_a"),
        (("partner", "partnership", "合作", "签约"), "partnership"),
        (("hiring", "jobs", "招聘"), "hiring"),
        (("10-k", "10-q", "8-k", "filing", "公告", "财报"), "filing"),
    )
    for needles, kind in rules:
        if any(needle in lower for needle in needles):
            return kind
    return default


def _parse_datetime(value: str | int | float | None) -> str:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc).isoformat()
    if value:
        text = str(value).strip()
        for pattern in ("%Y%m%dT%H%M%SZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(text, pattern).replace(tzinfo=timezone.utc).isoformat()
            except ValueError:
                pass
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).isoformat()
        except ValueError:
            try:
                parsed = parsedate_to_datetime(text)
                return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).isoformat()
            except (TypeError, ValueError):
                pass
    return utc_now().isoformat()


def _seed_companies(conn: Any, market: dict[str, Any]) -> dict[str, int]:
    now = utc_now().isoformat()
    company_ids: dict[str, int] = {}
    for item in market.get("companies", []):
        domain = _domain(item["domain"])
        conn.execute(
            """
            INSERT INTO companies(canonical_domain,name,name_zh,region,sector,stage,website,
                description_zh,first_seen_at,last_seen_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(canonical_domain) DO UPDATE SET
                name=excluded.name,name_zh=excluded.name_zh,region=excluded.region,
                sector=excluded.sector,stage=excluded.stage,website=excluded.website,
                description_zh=excluded.description_zh,last_seen_at=excluded.last_seen_at
            """,
            (
                domain, item["name"], item.get("name_zh"), item.get("region", "全球"),
                item.get("sector"), item.get("stage"), f"https://{domain}",
                item.get("description_zh"), now, now,
            ),
        )
        company_id = int(conn.execute("SELECT id FROM companies WHERE canonical_domain=?", (domain,)).fetchone()[0])
        company_ids[domain] = company_id
        aliases = {item["name"], item.get("name_zh") or "", domain, *item.get("aliases", [])}
        for alias in {x.strip() for x in aliases if x and x.strip()}:
            conn.execute("INSERT OR IGNORE INTO company_aliases(company_id,alias) VALUES(?,?)", (company_id, alias))
        for product in item.get("products", []):
            name = product[0]
            name_zh = product[1] if len(product) > 1 else name
            conn.execute(
                """INSERT INTO products(company_id,name,name_zh,category,first_seen_at,last_seen_at)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(company_id,name) DO UPDATE SET name_zh=excluded.name_zh,last_seen_at=excluded.last_seen_at""",
                (company_id, name, name_zh, item.get("sector"), now, now),
            )
    return company_ids


def _company_catalog(conn: Any) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT c.*, group_concat(a.alias, char(31)) aliases
           FROM companies c LEFT JOIN company_aliases a ON a.company_id=c.id
           GROUP BY c.id"""
    ).fetchall()
    return [{**dict(row), "aliases": (row["aliases"] or "").split(chr(31))} for row in rows]


def _matches(text: str, catalog: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lowered = text.casefold()
    matched: list[dict[str, Any]] = []
    for company in catalog:
        found = False
        for alias in company["aliases"]:
            term = alias.strip().casefold()
            if not term:
                continue
            if "." in term or any("\u4e00" <= char <= "\u9fff" for char in term):
                found = term in lowered
            else:
                found = re.search(rf"(?<![\w]){re.escape(term)}(?![\w])", lowered) is not None
            if found:
                break
        if found:
            matched.append(company)
    return matched


def _collect_hacker_news(client: PublicHttpClient, settings: dict[str, Any], catalog: list[dict[str, Any]]) -> list[MarketSignal]:
    if not settings.get("enabled", True):
        return []
    max_items = int(settings.get("max_items", 25))
    ids = client.get_json("https://hacker-news.firebaseio.com/v0/topstories.json")[:max_items]
    signals: list[MarketSignal] = []
    excluded = {"github.com", "youtube.com", "youtu.be", "medium.com", "substack.com"}
    for item_id in ids:
        item = client.get_json(f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json") or {}
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or f"https://news.ycombinator.com/item?id={item_id}")
        if not title:
            continue
        companies = _matches(f"{title} {url}", catalog)
        company_domains = [c["canonical_domain"] for c in companies]
        product_names: list[str] = []
        show_hn = title.lower().startswith("show hn:")
        if show_hn and not companies:
            domain = _domain(url)
            if domain and domain not in excluded:
                candidate = re.split(r"\s+[–—-]\s+|:", title.removeprefix("Show HN:").strip(), maxsplit=1)[0].strip()
                if 1 < len(candidate) <= 60:
                    company_domains = [domain]
                    product_names = [candidate]
        if not company_domains:
            continue
        kind = _signal_type(title, "product_launch" if show_hn else "discussion")
        signals.append(
            MarketSignal(
                fingerprint=_fingerprint("hacker_news", str(item_id)), source="Hacker News",
                source_url=f"https://news.ycombinator.com/item?id={item_id}", title=title,
                published_at=_parse_datetime(item.get("time")), signal_type=kind, region="国际",
                summary_zh=f"该公司或产品进入 Hacker News 热门讨论，当前互动反映开发者关注度。原始标题：{title}",
                engagement=float(item.get("score", 0)) + 0.3 * float(item.get("descendants", 0)),
                raw=item, company_domains=company_domains, product_names=product_names,
            )
        )
    return signals


def _collect_gdelt(client: PublicHttpClient, settings: dict[str, Any], catalog: list[dict[str, Any]]) -> list[MarketSignal]:
    if not settings.get("enabled", True):
        return []
    signals: dict[str, MarketSignal] = {}
    timespan = settings.get("timespan", "3d")
    max_records = min(250, int(settings.get("max_records", 150)))
    for start in range(0, len(catalog), 5):
        batch = catalog[start:start + 5]
        terms: list[str] = []
        for company in batch:
            useful = [a for a in company["aliases"] if len(a) >= 3 and "." not in a][:3]
            terms.extend(f'"{term}"' for term in useful)
        if not terms:
            continue
        query = "(" + " OR ".join(terms) + ")"
        params = urllib.parse.urlencode({
            "query": query, "mode": "ArtList", "maxrecords": max_records,
            "format": "json", "timespan": timespan, "sort": "DateDesc",
        })
        payload = client.get_json(f"https://api.gdeltproject.org/api/v2/doc/doc?{params}") or {}
        for article in payload.get("articles") or []:
            title = str(article.get("title") or "").strip()
            url = str(article.get("url") or "")
            matched = _matches(title, batch)
            if not title or not url or not matched:
                continue
            key = _fingerprint("gdelt", url)
            signals[key] = MarketSignal(
                fingerprint=key, source=f"GDELT · {article.get('domain') or 'news'}",
                source_url=url, title=title, published_at=_parse_datetime(article.get("seendate")),
                signal_type=_signal_type(title), region="国内" if article.get("sourcecountry") == "China" else "国际",
                summary_zh=f"新闻监测捕获到与该公司相关的新动态。原始标题：{title}",
                engagement=0, raw=article,
                company_domains=[c["canonical_domain"] for c in matched], product_names=[],
            )
    return list(signals.values())


def _collect_sec(client: PublicHttpClient, settings: dict[str, Any], catalog: list[dict[str, Any]]) -> list[MarketSignal]:
    if not settings.get("enabled") or not settings.get("user_agent"):
        return []
    by_domain = {c["canonical_domain"]: c for c in catalog}
    signals: list[MarketSignal] = []
    for entry in settings.get("ciks", []):
        company = by_domain.get(_domain(entry.get("domain", "")))
        if not company:
            continue
        cik = str(entry["cik"]).zfill(10)
        payload = client.get_json(
            f"https://data.sec.gov/submissions/CIK{cik}.json",
            {"User-Agent": settings["user_agent"]},
        )
        recent = (payload.get("filings") or {}).get("recent") or {}
        forms = recent.get("form") or []
        for index, form in enumerate(forms[:20]):
            accession = (recent.get("accessionNumber") or [""] * len(forms))[index]
            filed = (recent.get("filingDate") or [""] * len(forms))[index]
            if not accession or not filed:
                continue
            filed_date = datetime.fromisoformat(filed).replace(tzinfo=timezone.utc)
            if filed_date < utc_now() - timedelta(days=30):
                continue
            title = f"{company['name']} 提交 SEC {form} 文件"
            signals.append(MarketSignal(
                fingerprint=_fingerprint("sec", accession), source="SEC EDGAR",
                source_url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/",
                title=title, published_at=filed_date.isoformat(), signal_type="filing", region="美国",
                summary_zh=f"{company['name_zh'] or company['name']} 向美国 SEC 提交 {form} 文件。",
                engagement=0, raw={"form": form, "accession": accession},
                company_domains=[company["canonical_domain"]], product_names=[],
            ))
    return signals


def _collect_feeds(client: PublicHttpClient, feeds: list[dict[str, Any]], catalog: list[dict[str, Any]]) -> list[MarketSignal]:
    signals: list[MarketSignal] = []
    for feed in feeds:
        text = client.get_text(feed["url"])
        root = ET.fromstring(text)
        entries = root.findall(".//item") or root.findall("{http://www.w3.org/2005/Atom}entry")
        for entry in entries[:50]:
            title_node = entry.find("title")
            if title_node is None:
                title_node = entry.find("{http://www.w3.org/2005/Atom}title")
            link_node = entry.find("link")
            if link_node is None:
                link_node = entry.find("{http://www.w3.org/2005/Atom}link")
            date_node = entry.find("pubDate")
            if date_node is None:
                date_node = entry.find("{http://www.w3.org/2005/Atom}updated")
            title = (title_node.text or "").strip() if title_node is not None else ""
            url = ""
            if link_node is not None:
                url = (link_node.text or link_node.attrib.get("href") or "").strip()
            matched = _matches(title, catalog)
            if not title or not url or not matched:
                continue
            signals.append(MarketSignal(
                fingerprint=_fingerprint(feed.get("name", "official"), url),
                source=feed.get("name", "官方信息源"), source_url=url, title=title,
                published_at=_parse_datetime(date_node.text if date_node is not None else None),
                signal_type=_signal_type(title, "official"), region=feed.get("region", "国内"),
                summary_zh=f"官方信息源发布与该公司相关的新动态：{title}", engagement=0,
                raw={"feed": feed["url"]}, company_domains=[c["canonical_domain"] for c in matched],
                product_names=[],
            ))
    return signals


def _upsert_discovered_company(conn: Any, domain: str, name: str) -> int:
    now = utc_now().isoformat()
    conn.execute(
        """INSERT INTO companies(canonical_domain,name,name_zh,region,sector,stage,website,
            description_zh,first_seen_at,last_seen_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(canonical_domain) DO UPDATE SET last_seen_at=excluded.last_seen_at""",
        (domain, name, name, "国际", "新产品", "早期发现", f"https://{domain}",
         "从公开产品讨论中发现的早期公司或产品，尚待进一步验证。", now, now),
    )
    company_id = int(conn.execute("SELECT id FROM companies WHERE canonical_domain=?", (domain,)).fetchone()[0])
    conn.execute("INSERT OR IGNORE INTO company_aliases(company_id,alias) VALUES(?,?)", (company_id, name))
    return company_id


def _store_signals(conn: Any, signals: list[MarketSignal]) -> tuple[int, int]:
    now = utc_now().isoformat()
    added = 0
    linked = 0
    for signal in signals:
        existed = conn.execute("SELECT id FROM signals WHERE fingerprint=?", (signal.fingerprint,)).fetchone()
        conn.execute(
            """INSERT INTO signals(fingerprint,source,source_url,title,title_zh,published_at,signal_type,
                region,summary_zh,engagement,raw_json,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(fingerprint) DO UPDATE SET engagement=excluded.engagement,raw_json=excluded.raw_json""",
            (signal.fingerprint, signal.source, signal.source_url, signal.title, signal.title,
             signal.published_at, signal.signal_type, signal.region, signal.summary_zh,
             signal.engagement, json.dumps(signal.raw, ensure_ascii=False), now),
        )
        signal_id = int(conn.execute("SELECT id FROM signals WHERE fingerprint=?", (signal.fingerprint,)).fetchone()[0])
        if not existed:
            added += 1
        for index, domain in enumerate(signal.company_domains):
            row = conn.execute("SELECT id FROM companies WHERE canonical_domain=?", (_domain(domain),)).fetchone()
            if row:
                company_id = int(row[0])
            else:
                name = signal.product_names[index] if index < len(signal.product_names) else _domain(domain).split(".")[0].title()
                company_id = _upsert_discovered_company(conn, _domain(domain), name)
            product_id = None
            if index < len(signal.product_names):
                product_name = signal.product_names[index]
                conn.execute(
                    """INSERT OR IGNORE INTO products(company_id,name,name_zh,category,first_seen_at,last_seen_at)
                       VALUES(?,?,?,?,?,?)""",
                    (company_id, product_name, product_name, "新产品", now, now),
                )
                product_id = conn.execute(
                    "SELECT id FROM products WHERE company_id=? AND name=?", (company_id, product_name)
                ).fetchone()[0]
            before = conn.total_changes
            conn.execute(
                "INSERT OR IGNORE INTO signal_companies(signal_id,company_id,product_id,match_reason) VALUES(?,?,?,?)",
                (signal_id, company_id, product_id, "名称、别名或产品域名匹配"),
            )
            if conn.total_changes > before:
                linked += 1
    return added, linked


def _refresh_company_scores(conn: Any) -> None:
    now = utc_now()
    companies = conn.execute("SELECT * FROM companies").fetchall()
    weights = {"funding": 3.0, "m_and_a": 3.0, "product_launch": 2.4, "partnership": 2.0,
               "hiring": 1.6, "filing": 1.8, "official": 1.8, "discussion": 1.3, "news": 1.0}
    for company in companies:
        rows = conn.execute(
            """SELECT s.* FROM signals s JOIN signal_companies sc ON sc.signal_id=s.id
               WHERE sc.company_id=? AND s.published_at>=?""",
            (company["id"], (now - timedelta(days=30)).isoformat()),
        ).fetchall()
        seven = [r for r in rows if datetime.fromisoformat(r["published_at"]) >= now - timedelta(days=7)]
        weighted7 = sum(weights.get(r["signal_type"], 1.0) for r in seven)
        weighted30 = sum(weights.get(r["signal_type"], 1.0) for r in rows)
        sources = {r["source"] for r in rows}
        engagement = sum(float(r["engagement"] or 0) for r in seven)
        freshest_hours = min(
            ((now - datetime.fromisoformat(r["published_at"])).total_seconds() / 3600 for r in rows),
            default=9999,
        )
        heat = min(100.0,
            18 * math.log1p(weighted7) + 8 * math.log1p(weighted30)
            + min(15, len(sources) * 5) + min(15, math.log1p(engagement) * 2)
            + (10 if freshest_hours <= 24 else 5 if freshest_hours <= 72 else 0)
        )
        official = sum(1 for r in rows if r["source"] == "SEC EDGAR" or "政府" in r["source"] or "交易所" in r["source"])
        confidence = min(100.0, 20 + len(sources) * 15 + min(25, len(rows) * 3) + min(20, official * 10)) if rows else 15.0
        conn.execute(
            """UPDATE companies SET heat_score=?,confidence_score=?,signal_count_7d=?,signal_count_30d=? WHERE id=?""",
            (round(heat, 2), round(confidence, 2), len(seven), len(rows), company["id"]),
        )
        conn.execute(
            """INSERT INTO company_score_snapshots(company_id,snapshot_date,heat_score,confidence_score,signal_count_7d,signal_count_30d)
               VALUES(?,?,?,?,?,?) ON CONFLICT(company_id,snapshot_date) DO UPDATE SET
               heat_score=excluded.heat_score,confidence_score=excluded.confidence_score,
               signal_count_7d=excluded.signal_count_7d,signal_count_30d=excluded.signal_count_30d""",
            (company["id"], date.today().isoformat(), round(heat, 2), round(confidence, 2), len(seven), len(rows)),
        )


def collect_market(config: Config) -> dict[str, Any]:
    init_db(config.database_path)
    market = config.market
    if not market.get("enabled", True):
        return {"signals": 0, "companies": 0, "source_errors": []}
    client = PublicHttpClient(int(market.get("request_timeout_seconds", 20)))
    with transaction(config.database_path) as conn:
        run_id = begin_run(conn, "market")
        _seed_companies(conn, market)
        catalog = _company_catalog(conn)

    signals: list[MarketSignal] = []
    source_errors: list[str] = []
    succeeded = 0
    collectors = (
        ("Hacker News", lambda: _collect_hacker_news(client, market.get("hacker_news", {}), catalog)),
        ("GDELT", lambda: _collect_gdelt(client, market.get("gdelt", {}), catalog)),
        ("SEC EDGAR", lambda: _collect_sec(client, market.get("sec", {}), catalog)),
        ("官方 RSS", lambda: _collect_feeds(client, market.get("official_feeds", []), catalog)),
    )
    for name, collector in collectors:
        try:
            collected = collector()
            signals.extend(collected)
            succeeded += 1
        except Exception as exc:
            source_errors.append(f"{name}: {exc}")

    with transaction(config.database_path) as conn:
        added, linked = _store_signals(conn, signals)
        _refresh_company_scores(conn)
        companies = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
        if succeeded:
            conn.execute(
                "UPDATE collection_runs SET finished_at=?,status='complete',discovered_count=?,error=? WHERE id=?",
                (utc_now().isoformat(), added, "; ".join(source_errors) or None, run_id),
            )
        else:
            finish_run(conn, run_id, 0, "; ".join(source_errors) or "没有可用数据源")
    return {
        "signals": added, "linked": linked, "companies": companies,
        "source_errors": source_errors,
    }


def load_company_cards(database_path: str | Path) -> list[dict[str, Any]]:
    with connect(database_path) as conn:
        companies = conn.execute(
            """SELECT c.*,
                (SELECT COUNT(*) FROM products p WHERE p.company_id=c.id) product_count,
                (SELECT MAX(s.published_at) FROM signals s JOIN signal_companies sc ON sc.signal_id=s.id WHERE sc.company_id=c.id) latest_signal_at
               FROM companies c ORDER BY c.heat_score DESC,c.confidence_score DESC,c.name"""
        ).fetchall()
    return [dict(row) for row in companies]


def load_company_timeline(database_path: str | Path, company_id: int, limit: int = 30) -> list[dict[str, Any]]:
    with connect(database_path) as conn:
        rows = conn.execute(
            """SELECT s.* FROM signals s JOIN signal_companies sc ON sc.signal_id=s.id
               WHERE sc.company_id=? ORDER BY s.published_at DESC LIMIT ?""",
            (company_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]

