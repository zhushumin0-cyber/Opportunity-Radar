from __future__ import annotations

import html
import json
import sqlite3
from datetime import date, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .config import Config
from .db import connect, init_db


CSS = """
:root{--bg:#091018;--panel:#111b26;--line:#233143;--text:#eaf1f8;--muted:#8ca0b5;--cyan:#40d9c4;--amber:#ffbf69;--red:#ff6b7a}*{box-sizing:border-box}body{margin:0;background:radial-gradient(circle at 15% 0,#132b36 0,transparent 30%),var(--bg);color:var(--text);font:15px/1.5 Inter,ui-sans-serif,system-ui,sans-serif}main{max-width:1200px;margin:auto;padding:42px 22px}.eyebrow{text-transform:uppercase;letter-spacing:.16em;color:var(--cyan);font-size:12px;font-weight:800}h1{font-size:clamp(32px,5vw,62px);line-height:1;margin:10px 0 14px;max-width:800px}.lead{color:var(--muted);font-size:17px;max-width:730px}.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:28px 0}.stat,.card{background:rgba(17,27,38,.9);border:1px solid var(--line);border-radius:16px}.stat{padding:18px}.stat b{display:block;font-size:25px}.stat span,.meta{color:var(--muted);font-size:13px}.toolbar{display:flex;gap:10px;flex-wrap:wrap;margin:20px 0}input,select,button{background:#0e1721;color:var(--text);border:1px solid var(--line);border-radius:10px;padding:11px 13px}input{flex:1;min-width:220px}button{cursor:pointer;background:var(--cyan);color:#041413;font-weight:800}.grid{display:grid;gap:12px}.card{padding:20px;display:grid;grid-template-columns:68px 1fr auto;gap:18px;align-items:start}.score{width:64px;min-height:78px;display:flex;flex-direction:column;align-items:center;justify-content:center;border-radius:14px;background:#0b2828;color:var(--cyan)}.score strong{font-size:20px;line-height:1.05}.score small{font-size:10px;color:#8fbcb7;margin-top:3px}.score .rank{font-size:11px;color:var(--muted);margin-bottom:5px}.card h2{font-size:19px;margin:0 0 6px}.card h2 a{color:var(--text);text-decoration:none}.desc{color:#d2dce5;margin:0 0 12px}.tags{display:flex;gap:6px;flex-wrap:wrap}.tag{font-size:12px;color:#b6c7d7;background:#182634;padding:4px 8px;border-radius:999px}.metrics{text-align:right;white-space:nowrap}.metrics b{display:block;font-size:20px}.up{color:var(--cyan)}.unknown{color:var(--muted)}details{margin-top:13px;border-top:1px solid var(--line);padding-top:10px}summary{cursor:pointer;color:var(--cyan);font-size:13px}.detail-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px 18px;margin:12px 0;color:#b8c6d3;font-size:13px}.original{color:var(--muted);font-size:13px;margin:8px 0 0}footer{color:var(--muted);margin:26px 0;font-size:13px}@media(max-width:700px){.stats{grid-template-columns:1fr}.card{grid-template-columns:54px 1fr}.score{width:52px;min-height:72px}.metrics{grid-column:2;text-align:left;display:flex;gap:18px}.metrics b{font-size:16px}.detail-grid{grid-template-columns:1fr}}
"""


CATEGORY_RULES = (
    (("ai-agent", "ai agent", "agentic", "copilot", "coworker"), "AI 智能体与任务自动化", "构建能够理解上下文、调用工具并执行任务的智能体应用"),
    (("mcp", "model context protocol"), "MCP 工具与模型集成", "把外部工具、数据或执行环境接入 AI 智能体"),
    (("llm", "inference", "model-provider", "openai-compatible"), "大模型基础设施", "运行、接入或管理大语言模型及其推理能力"),
    (("rag", "embedding", "vector-database", "vector database"), "RAG 与知识检索", "为 AI 应用提供检索、知识增强和上下文处理能力"),
    (("observability", "tracing", "evaluation", "evals", "regression-testing", "ai-testing"), "AI 可观测性与评测", "追踪模型或智能体运行过程，评估质量并发现回归问题"),
    (("security", "threat-model", "appsec", "sandbox", "isolation"), "安全与隔离执行", "分析安全风险，或为代码和智能体提供受控执行环境"),
    (("developer-tools", "cli", "sdk", "codegen", "coding agent", "typescript"), "开发者工具", "改善开发、调试、代码生成或工程自动化流程"),
    (("prompt", "system-design", "course", "learn", "reference library"), "提示词与工程知识", "沉淀可复用的 AI 工程方法、提示词或参考资料"),
    (("photo", "image", "svg", "vector-graphics", "logo-design"), "图像与视觉创作", "进行图片编辑、矢量设计或视觉内容生产"),
    (("video", "motion-graphics", "compositing"), "视频与动态图形", "完成视频编辑、合成或动态图形制作"),
    (("pdf", "document", "word", "presentation", "slide"), "文档与办公效率", "查看、编辑或生成文档及演示内容"),
    (("cad", "3d-modeling", "parametric", "brep"), "三维设计与 CAD", "进行参数化建模、工程设计或三维内容生产"),
    (("sql", "database", "data-pipeline"), "数据与数据库工具", "处理数据库访问、数据管道或类型安全的数据开发"),
    (("gpu", "vram", "kubernetes", "cloudflare", "self-hosted"), "基础设施与运维", "部署、监控或自托管开发及 AI 工作负载"),
    (("iphone", "esp32", "computer-use", "usb-hid"), "设备控制与自动化", "让软件或 AI 模型感知并操作真实设备"),
    (("game", "minecraft", "voxel", "gamedev"), "游戏与图形开发", "构建游戏、图形引擎或相关开发工具"),
)


def chinese_overview(row: sqlite3.Row | dict) -> tuple[str, list[str]]:
    topics = json.loads(row["topics_json"] or "[]")
    keywords = json.loads(row["matched_keywords_json"] or "[]")
    corpus = " ".join([row["full_name"], row["description"] or "", *topics, *keywords]).lower()
    matches: list[tuple[str, str]] = []
    for needles, category, purpose in CATEGORY_RULES:
        if any(needle in corpus for needle in needles):
            matches.append((category, purpose))
    if not matches:
        matches.append(("开源软件与新兴工具", "探索新的软件能力或改进现有工作流程"))
    matches = matches[:3]
    categories = [item[0] for item in matches]
    purposes = "；".join(dict.fromkeys(item[1] for item in matches))
    language = row["language"] or "未标注语言"
    maintainer = "组织" if row["owner_type"] == "Organization" else "个人开发者"
    license_name = row["license"] if row["license"] and row["license"] != "NOASSERTION" else "未明确声明"
    summary = (
        f"这是一个聚焦{ '、'.join(categories) }的开源项目，主要用于{purposes}。"
        f"项目以 {language} 为主要开发语言，由{maintainer}维护，采用 {license_name} 许可证。"
    )
    return summary, categories


def _rows(conn: sqlite3.Connection, search: str, language: str, limit: int) -> list[sqlite3.Row]:
    clauses = ["1=1"]
    args: list[object] = []
    if search:
        clauses.append("(full_name LIKE ? OR description LIKE ? OR matched_keywords_json LIKE ?)")
        term = f"%{search}%"
        args.extend([term, term, term])
    if language:
        clauses.append("language = ?")
        args.append(language)
    args.append(limit)
    return conn.execute(
        f"SELECT * FROM repositories WHERE {' AND '.join(clauses)} ORDER BY trend_score DESC, current_stars DESC LIMIT ?",
        args,
    ).fetchall()


def _project_dict(row: sqlite3.Row) -> dict:
    item = dict(row)
    item["topics"] = json.loads(item.pop("topics_json") or "[]")
    item["matched_keywords"] = json.loads(item.pop("matched_keywords_json") or "[]")
    item["summary_zh"], item["categories_zh"] = chinese_overview(row)
    return item


def render_dashboard(db_path: Path, search: str = "", language: str = "", limit: int = 100) -> str:
    with connect(db_path) as conn:
        rows = _rows(conn, search, language, limit)
        total = conn.execute("SELECT COUNT(*) FROM repositories").fetchone()[0]
        last_run = conn.execute("SELECT * FROM collection_runs ORDER BY id DESC LIMIT 1").fetchone()
        languages = [r[0] for r in conn.execute("SELECT DISTINCT language FROM repositories WHERE language IS NOT NULL ORDER BY language")]
    cards = "".join(_render_card(row, rank) for rank, row in enumerate(rows, 1)) or '<div class="card"><div></div><div><h2>暂无项目</h2><p class="desc">运行采集或 demo 数据命令后，这里会显示机会信号。</p></div></div>'
    lang_options = '<option value="">全部语言</option>' + "".join(
        f'<option value="{html.escape(x)}" {"selected" if x == language else ""}>{html.escape(x)}</option>' for x in languages
    )
    last_text = html.escape(last_run["finished_at"][:16].replace("T", " ")) if last_run and last_run["finished_at"] else "尚未采集"
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Opportunity Radar</title><style>{CSS}</style></head><body><main>
<div class="eyebrow">Open-source intelligence · MVP</div><h1>AI & Developer Tools<br>机会雷达</h1><p class="lead">追踪新兴 GitHub 项目的增长、活跃度和关键词信号。趋势分不是“最受欢迎”排名，而是用于发现正在加速的早期项目。</p>
<section class="stats"><div class="stat"><b>{total}</b><span>已去重项目</span></div><div class="stat"><b>{len(rows)}</b><span>当前结果</span></div><div class="stat"><b>{last_text}</b><span>最近采集（UTC）</span></div></section>
<form class="toolbar"><input name="q" value="{html.escape(search)}" placeholder="搜索项目、描述或关键词"><select name="language">{lang_options}</select><button>筛选信号</button></form>
<section class="grid">{cards}</section><footer>7/30 日增量来自本地每日快照；数据不足时显示「积累中」。API: <a href="/api/projects" style="color:var(--cyan)">/api/projects</a> · 健康检查: /healthz</footer></main></body></html>"""


def _render_card(row: sqlite3.Row, rank: int) -> str:
    topics = json.loads(row["topics_json"] or "[]")[:5]
    tags = "".join(f'<span class="tag">{html.escape(str(x))}</span>' for x in topics)
    g7 = '<span class="unknown">7d 积累中</span>' if row["growth_7d"] is None else f'<span class="up">7d +{row["growth_7d"]:,}</span>'
    g30 = '<span class="unknown">30d 积累中</span>' if row["growth_30d"] is None else f'<span class="up">30d +{row["growth_30d"]:,}</span>'
    summary, categories = chinese_overview(row)
    original = html.escape(row["description"] or "项目暂未提供英文简介")
    created = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")).date()
    age_days = max(0, (date.today() - created).days)
    pushed = (row["pushed_at"] or "未知")[:10]
    license_name = row["license"] if row["license"] and row["license"] != "NOASSERTION" else "未声明"
    keyword_text = "、".join(json.loads(row["matched_keywords_json"] or "[]")) or "无"
    category_tags = "".join(f'<span class="tag">{html.escape(x)}</span>' for x in categories)
    return f"""<article class="card"><div class="score"><span class="rank">排名 #{rank}</span><strong>{row['trend_score']:.1f}</strong><small>趋势分</small></div><div><h2><a href="{html.escape(row['html_url'])}" target="_blank" rel="noreferrer">{html.escape(row['full_name'])} ↗</a></h2><p class="desc">{html.escape(summary)}</p><div class="tags"><span class="tag">{html.escape(row['language'] or '未知语言')}</span>{category_tags}{tags}</div><details><summary>查看完整项目档案</summary><div class="detail-grid"><span>创建时间：{created.isoformat()}（约 {age_days} 天）</span><span>最近提交：{html.escape(pushed)}</span><span>维护主体：{'组织' if row['owner_type'] == 'Organization' else '个人开发者'}</span><span>许可证：{html.escape(license_name)}</span><span>Fork：{row['current_forks']:,}</span><span>开放 Issue：{row['open_issues']:,}</span><span>命中雷达词：{html.escape(keyword_text)}</span><span>趋势评分：{row['trend_score']:.2f} / 100</span></div><p class="original">英文原始简介：{original}</p></details></div><div class="metrics"><div><b>★ {row['current_stars']:,}</b><span class="meta">stars</span></div><div>{g7} · {g30}</div></div></article>"""


def make_handler(config: Config):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            if parsed.path == "/healthz":
                self._send_json({"status": "ok"})
                return
            if parsed.path == "/api/projects":
                with connect(config.database_path) as conn:
                    rows = _rows(conn, params.get("q", [""])[0], params.get("language", [""])[0], config.dashboard.page_size)
                self._send_json({"projects": [_project_dict(row) for row in rows], "count": len(rows)})
                return
            if parsed.path == "/":
                body = render_dashboard(config.database_path, params.get("q", [""])[0], params.get("language", [""])[0], config.dashboard.page_size).encode()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def _send_json(self, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt: str, *args: object) -> None:
            print(f"[web] {self.address_string()} {fmt % args}")

    return Handler


def serve(config: Config) -> None:
    init_db(config.database_path)
    server = ThreadingHTTPServer((config.dashboard.host, config.dashboard.port), make_handler(config))
    print(f"Opportunity Radar: http://{config.dashboard.host}:{config.dashboard.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

