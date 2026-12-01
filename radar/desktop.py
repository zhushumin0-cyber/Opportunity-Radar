from __future__ import annotations

import json
import queue
import re
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from .collector import collect_github
from .career import load_career_companies, load_career_jobs, seed_career_data
from .config import Config, load_config
from .db import connect, init_db
from .market import collect_market, load_company_cards, load_company_timeline
from .web import chinese_overview


BG = "#091018"
PANEL = "#111b26"
PANEL_2 = "#162332"
LINE = "#26384c"
TEXT = "#eaf1f8"
MUTED = "#8ca0b5"
CYAN = "#40d9c4"
AMBER = "#ffbf69"
RED = "#ff7a86"


def load_projects(database_path: Path) -> list[dict]:
    with connect(database_path) as conn:
        rows = conn.execute(
            "SELECT * FROM repositories ORDER BY trend_score DESC, current_stars DESC"
        ).fetchall()
    return [dict(row) for row in rows]


class OpportunityRadarApp:
    def __init__(self, root: tk.Tk, config: Config):
        self.root = root
        self.config = config
        self.projects: list[dict] = []
        self.visible_projects: list[dict] = []
        self.project_by_iid: dict[str, dict] = {}
        self.companies: list[dict] = []
        self.visible_companies: list[dict] = []
        self.company_by_iid: dict[str, dict] = {}
        self.career_companies: list[dict] = []
        self.visible_career_companies: list[dict] = []
        self.career_by_iid: dict[str, dict] = {}
        self.worker: threading.Thread | None = None
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()

        self.root.title("Opportunity Radar · AI 与开发者工具机会雷达")
        icon_path = Path(__file__).resolve().parents[1] / "outputs" / "opportunity-radar.ico"
        if icon_path.exists():
            try:
                self.root.iconbitmap(default=str(icon_path))
            except tk.TclError:
                pass
        self.root.geometry("1260x820")
        self.root.minsize(980, 680)
        self.root.configure(bg=BG)
        self._configure_style()
        self._build_ui()
        self.reload_from_database()
        self.root.after(450, self._auto_refresh_on_launch)
        self.root.after(250, self._drain_events)

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Status.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("CardValue.TLabel", background=PANEL, foreground=TEXT, font=("Segoe UI Semibold", 20))
        style.configure("CardLabel.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 9))
        style.configure(
            "Accent.TButton",
            background=CYAN,
            foreground="#041413",
            borderwidth=0,
            padding=(14, 9),
            font=("Segoe UI Semibold", 9),
        )
        style.map("Accent.TButton", background=[("active", "#69ead8"), ("disabled", "#385a59")])
        style.configure(
            "Secondary.TButton",
            background=PANEL_2,
            foreground=TEXT,
            bordercolor=LINE,
            padding=(12, 8),
            font=("Segoe UI", 9),
        )
        style.map("Secondary.TButton", background=[("active", "#203348")])
        style.configure(
            "Treeview",
            background=PANEL,
            fieldbackground=PANEL,
            foreground=TEXT,
            bordercolor=LINE,
            rowheight=34,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Treeview.Heading",
            background=PANEL_2,
            foreground=MUTED,
            bordercolor=LINE,
            relief="flat",
            font=("Segoe UI Semibold", 9),
        )
        style.map("Treeview", background=[("selected", "#164a4a")], foreground=[("selected", TEXT)])
        style.configure(
            "Radar.TCombobox",
            fieldbackground=PANEL_2,
            background=PANEL_2,
            foreground=TEXT,
            arrowcolor=TEXT,
            bordercolor=LINE,
            lightcolor=LINE,
            darkcolor=LINE,
            padding=(8, 7),
        )
        style.map(
            "Radar.TCombobox",
            fieldbackground=[("readonly", PANEL_2)],
            background=[("readonly", PANEL_2)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", PANEL_2)],
            selectforeground=[("readonly", TEXT)],
        )
        style.configure("Horizontal.TProgressbar", background=CYAN, troughcolor=PANEL_2, bordercolor=PANEL_2)
        style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 8))
        style.configure(
            "TNotebook.Tab", background=PANEL, foreground=MUTED, borderwidth=0,
            padding=(18, 10), font=("Segoe UI Semibold", 10),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", PANEL_2), ("active", PANEL_2)],
            foreground=[("selected", CYAN), ("active", TEXT)],
        )

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=(24, 22, 24, 18))
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x")
        title_block = ttk.Frame(header)
        title_block.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_block,
            text="OPPORTUNITY INTELLIGENCE · DESKTOP",
            bg=BG,
            fg=CYAN,
            font=("Segoe UI Semibold", 9),
        ).pack(anchor="w")
        tk.Label(
            title_block,
            text="AI 与开发者工具机会雷达",
            bg=BG,
            fg=TEXT,
            font=("Segoe UI Semibold", 27),
        ).pack(anchor="w", pady=(4, 2))
        ttk.Label(
            title_block,
            text="开源项目与公司 / 产品分开监测；打开应用自动刷新公开机会信号。",
            style="Muted.TLabel",
        ).pack(anchor="w")

        actions = ttk.Frame(header)
        actions.pack(side="right", anchor="n", pady=(8, 0))
        self.open_button = ttk.Button(
            actions, text="打开 GitHub", style="Secondary.TButton", command=self.open_selected, state="disabled"
        )
        self.open_button.pack(side="left", padx=(0, 8))
        self.refresh_button = ttk.Button(
            actions, text="更新全部", style="Accent.TButton", command=self.refresh_from_github
        )
        self.refresh_button.pack(side="left")

        stats = ttk.Frame(outer)
        stats.pack(fill="x", pady=(20, 14))
        self.total_value = self._stat_card(stats, "已跟踪项目", 0)
        self.visible_value = self._stat_card(stats, "当前结果", 1)
        self.updated_value = self._stat_card(stats, "最近采集（本地时间）", 2)
        stats.columnconfigure((0, 1, 2), weight=1, uniform="stats")

        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="both", expand=True)
        github_tab = ttk.Frame(self.notebook, padding=(0, 12, 0, 0))
        company_tab = ttk.Frame(self.notebook, padding=(0, 12, 0, 0))
        career_tab = ttk.Frame(self.notebook, padding=(0, 12, 0, 0))
        self.notebook.add(github_tab, text="开源项目")
        self.notebook.add(company_tab, text="公司 / 产品")
        self.notebook.add(career_tab, text="AI 初创求职")
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        filters = ttk.Frame(github_tab)
        filters.pack(fill="x", pady=(0, 12))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.apply_filters())
        self.search_placeholder = "搜索项目、中文方向、Topics 或关键词……"
        self.search_is_placeholder = False
        search_border = tk.Frame(filters, bg=LINE, highlightthickness=0)
        search_border.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.search_entry = tk.Entry(
            search_border,
            textvariable=self.search_var,
            bg=PANEL_2,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            font=("Segoe UI", 10),
        )
        self.search_entry.pack(fill="x", expand=True, ipady=9, padx=1, pady=1)
        self.search_entry.bind("<FocusIn>", self._on_search_focus_in)
        self.search_entry.bind("<FocusOut>", self._on_search_focus_out)

        self.language_var = tk.StringVar(value="全部语言")
        self.language_box = ttk.Combobox(
            filters,
            textvariable=self.language_var,
            state="readonly",
            style="Radar.TCombobox",
            width=18,
            values=("全部语言",),
        )
        self.language_box.pack(side="left", ipady=5)
        self.language_box.bind("<<ComboboxSelected>>", lambda _event: self.apply_filters())

        body = ttk.Panedwindow(github_tab, orient="horizontal")
        body.pack(fill="both", expand=True)

        table_panel = ttk.Frame(body, style="Panel.TFrame", padding=1)
        detail_panel = ttk.Frame(body, style="Panel.TFrame", padding=(18, 16))
        body.add(table_panel, weight=3)
        body.add(detail_panel, weight=2)

        columns = ("rank", "name", "score", "stars", "growth7", "growth30", "language")
        self.tree = ttk.Treeview(table_panel, columns=columns, show="headings", selectmode="browse")
        headings = {
            "rank": "排名",
            "name": "项目",
            "score": "趋势分",
            "stars": "Stars",
            "growth7": "7 日",
            "growth30": "30 日",
            "language": "语言",
        }
        widths = {"rank": 56, "name": 255, "score": 70, "stars": 86, "growth7": 80, "growth30": 80, "language": 90}
        for column in columns:
            self.tree.heading(column, text=headings[column])
            self.tree.column(column, width=widths[column], minwidth=50, anchor="w" if column == "name" else "center")
        scrollbar = ttk.Scrollbar(table_panel, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda _event: self.open_selected())

        tk.Label(
            detail_panel,
            text="项目档案",
            bg=PANEL,
            fg=CYAN,
            font=("Segoe UI Semibold", 10),
        ).pack(anchor="w")
        self.detail_title = tk.Label(
            detail_panel,
            text="请选择一个项目",
            bg=PANEL,
            fg=TEXT,
            justify="left",
            anchor="w",
            font=("Segoe UI Semibold", 16),
        )
        self.detail_title.pack(fill="x", pady=(8, 10))
        self.detail_text = tk.Text(
            detail_panel,
            wrap="word",
            bg=PANEL,
            fg="#cbd7e2",
            insertbackground=TEXT,
            selectbackground="#225e5d",
            relief="flat",
            borderwidth=0,
            font=("Segoe UI", 10),
            padx=0,
            pady=0,
        )
        self.detail_text.pack(fill="both", expand=True)
        self.detail_text.insert("1.0", "从左侧列表选择项目，可查看中文概述、技术方向、许可证和活跃度信息。")
        self.detail_text.configure(state="disabled")

        self._build_company_tab(company_tab)
        self._build_career_tab(career_tab)

        status_panel = ttk.Frame(outer, style="Panel.TFrame", padding=(12, 8))
        status_panel.pack(fill="x", pady=(12, 0))
        self.status_var = tk.StringVar(value="准备就绪")
        self.status_label = ttk.Label(status_panel, textvariable=self.status_var, style="Status.TLabel")
        self.status_label.pack(side="left", fill="x", expand=True)
        self.progress = ttk.Progressbar(status_panel, mode="indeterminate", length=160)
        self.progress.pack(side="right")
        self._show_search_placeholder()

    def _stat_card(self, parent: ttk.Frame, label: str, column: int) -> ttk.Label:
        card = ttk.Frame(parent, style="Panel.TFrame", padding=(18, 14))
        card.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 6, 0 if column == 2 else 6))
        value = ttk.Label(card, text="—", style="CardValue.TLabel")
        value.pack(anchor="w")
        ttk.Label(card, text=label, style="CardLabel.TLabel").pack(anchor="w", pady=(2, 0))
        return value

    def _build_company_tab(self, parent: ttk.Frame) -> None:
        summary = ttk.Frame(parent)
        summary.pack(fill="x", pady=(0, 12))
        self.company_total_value = self._stat_card(summary, "监测公司 / 产品", 0)
        self.company_signal_value = self._stat_card(summary, "近 7 日有效信号", 1)
        self.company_region_value = self._stat_card(summary, "覆盖市场", 2)
        summary.columnconfigure((0, 1, 2), weight=1, uniform="company-stats")

        filters = ttk.Frame(parent)
        filters.pack(fill="x", pady=(0, 12))
        tk.Label(
            filters, text="检索公司、产品或赛道", bg=BG, fg=TEXT,
            font=("Segoe UI Semibold", 10),
        ).pack(side="left", padx=(0, 10))
        search_border = tk.Frame(filters, bg=LINE, highlightthickness=0)
        search_border.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.company_search_var = tk.StringVar()
        self.company_search_var.trace_add("write", lambda *_: self.apply_company_filters())
        self.company_search_entry = tk.Entry(
            search_border, textvariable=self.company_search_var, bg=PANEL_2, fg=TEXT,
            insertbackground=TEXT, relief="flat", font=("Segoe UI", 10),
        )
        self.company_search_entry.pack(fill="x", expand=True, ipady=9, padx=1, pady=1)
        self.company_region_var = tk.StringVar(value="全部市场")
        self.company_region_box = ttk.Combobox(
            filters, textvariable=self.company_region_var, state="readonly",
            style="Radar.TCombobox", width=14, values=("全部市场",),
        )
        self.company_region_box.pack(side="left", ipady=5)
        self.company_region_box.bind("<<ComboboxSelected>>", lambda _event: self.apply_company_filters())

        body = ttk.Panedwindow(parent, orient="horizontal")
        body.pack(fill="both", expand=True)
        table_panel = ttk.Frame(body, style="Panel.TFrame", padding=1)
        detail_panel = ttk.Frame(body, style="Panel.TFrame", padding=(18, 16))
        body.add(table_panel, weight=3)
        body.add(detail_panel, weight=2)

        columns = ("rank", "name", "region", "sector", "heat", "confidence", "signals")
        self.company_tree = ttk.Treeview(table_panel, columns=columns, show="headings", selectmode="browse")
        headings = {
            "rank": "排名", "name": "公司 / 产品", "region": "市场", "sector": "赛道",
            "heat": "热度", "confidence": "可信度", "signals": "7日 / 30日",
        }
        widths = {"rank": 55, "name": 205, "region": 70, "sector": 140, "heat": 70, "confidence": 75, "signals": 95}
        for column in columns:
            self.company_tree.heading(column, text=headings[column])
            self.company_tree.column(
                column, width=widths[column], minwidth=50,
                anchor="w" if column in {"name", "sector"} else "center",
            )
        scrollbar = ttk.Scrollbar(table_panel, orient="vertical", command=self.company_tree.yview)
        self.company_tree.configure(yscrollcommand=scrollbar.set)
        self.company_tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.company_tree.bind("<<TreeviewSelect>>", self._on_company_select)
        self.company_tree.bind("<Double-1>", lambda _event: self.open_selected_company())

        tk.Label(
            detail_panel, text="公司 / 产品档案", bg=PANEL, fg=CYAN,
            font=("Segoe UI Semibold", 10),
        ).pack(anchor="w")
        self.company_detail_title = tk.Label(
            detail_panel, text="请选择一家公司", bg=PANEL, fg=TEXT, justify="left",
            anchor="w", font=("Segoe UI Semibold", 16),
        )
        self.company_detail_title.pack(fill="x", pady=(8, 10))
        self.company_detail_text = tk.Text(
            detail_panel, wrap="word", bg=PANEL, fg="#cbd7e2", insertbackground=TEXT,
            selectbackground="#225e5d", relief="flat", borderwidth=0,
            font=("Segoe UI", 10), padx=0, pady=0,
        )
        self.company_detail_text.pack(fill="both", expand=True)
        self.company_detail_text.insert(
            "1.0", "左侧按热度展示国内外公司与产品。选择后可查看中文简介、评分和最近公开信号。",
        )
        self.company_detail_text.configure(state="disabled")

    def _build_career_tab(self, parent: ttk.Frame) -> None:
        summary = ttk.Frame(parent)
        summary.pack(fill="x", pady=(0, 12))
        self.career_total_value = self._stat_card(summary, "候选公司", 0)
        self.career_verified_value = self._stat_card(summary, "A 级官方证据", 1)
        self.career_target_value = self._stat_card(summary, "深圳 / 中国远程", 2)
        summary.columnconfigure((0, 1, 2), weight=1, uniform="career-stats")

        filters = ttk.Frame(parent)
        filters.pack(fill="x", pady=(0, 12))
        self.career_search_var = tk.StringVar()
        self.career_search_var.trace_add("write", lambda *_: self.apply_career_filters())
        border = tk.Frame(filters, bg=LINE)
        border.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Entry(
            border, textvariable=self.career_search_var, bg=PANEL_2, fg=TEXT,
            insertbackground=TEXT, relief="flat", font=("Segoe UI", 10),
        ).pack(fill="x", expand=True, ipady=9, padx=1, pady=1)
        self.career_mode_var = tk.StringVar(value="全部办公方式")
        self.career_stage_var = tk.StringVar(value="全部融资阶段")
        self.career_grade_var = tk.StringVar(value="全部证据等级")
        boxes = (
            (self.career_mode_var, ("全部办公方式", "深圳本地", "中国远程", "远程待核实"), 14),
            (self.career_stage_var, ("全部融资阶段", "Seed–Series A", "融资待核实", "阶段不匹配"), 14),
            (self.career_grade_var, ("全部证据等级", "A", "B", "C"), 13),
        )
        for variable, values, width in boxes:
            box = ttk.Combobox(
                filters, textvariable=variable, values=values, state="readonly",
                style="Radar.TCombobox", width=width,
            )
            box.pack(side="left", padx=(0, 8), ipady=5)
            box.bind("<<ComboboxSelected>>", lambda _event: self.apply_career_filters())

        body = ttk.Panedwindow(parent, orient="horizontal")
        body.pack(fill="both", expand=True)
        table_panel = ttk.Frame(body, style="Panel.TFrame", padding=1)
        detail_panel = ttk.Frame(body, style="Panel.TFrame", padding=(18, 16))
        body.add(table_panel, weight=3)
        body.add(detail_panel, weight=2)
        columns = ("rank", "company", "stage", "mode", "job", "grade", "fit")
        self.career_tree = ttk.Treeview(table_panel, columns=columns, show="headings", selectmode="browse")
        headings = {"rank":"排名", "company":"公司", "stage":"融资", "mode":"办公", "job":"目标岗位", "grade":"证据", "fit":"匹配"}
        widths = {"rank":52, "company":155, "stage":110, "mode":100, "job":190, "grade":58, "fit":62}
        for column in columns:
            self.career_tree.heading(column, text=headings[column])
            self.career_tree.column(column, width=widths[column], minwidth=48, anchor="w" if column in {"company", "job"} else "center")
        scroll = ttk.Scrollbar(table_panel, orient="vertical", command=self.career_tree.yview)
        self.career_tree.configure(yscrollcommand=scroll.set)
        self.career_tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.career_tree.bind("<<TreeviewSelect>>", self._on_career_select)
        self.career_tree.bind("<Double-1>", lambda _event: self.open_selected_career())

        tk.Label(detail_panel, text="求职尽调档案", bg=PANEL, fg=CYAN, font=("Segoe UI Semibold", 10)).pack(anchor="w")
        self.career_detail_title = tk.Label(
            detail_panel, text="请选择一家公司", bg=PANEL, fg=TEXT, justify="left",
            anchor="w", font=("Segoe UI Semibold", 16),
        )
        self.career_detail_title.pack(fill="x", pady=(8, 10))
        self.career_detail_text = tk.Text(
            detail_panel, wrap="word", bg=PANEL, fg="#cbd7e2", insertbackground=TEXT,
            selectbackground="#225e5d", relief="flat", borderwidth=0, font=("Segoe UI", 10),
        )
        self.career_detail_text.pack(fill="both", expand=True)
        self.career_detail_text.insert(
            "1.0", "按匹配度、融资阶段、办公方式和证据等级筛选。A 级表示官方公司或官方招聘系统证据；“待核实”不会被当作事实。",
        )
        self.career_detail_text.configure(state="disabled")

    def _on_tab_changed(self, _event: object = None) -> None:
        if not hasattr(self, "notebook"):
            return
        active = self.notebook.index(self.notebook.select())
        self.open_button.configure(text=("打开 GitHub", "打开官网", "打开岗位")[active])
        if active == 1:
            self._set_company_open_state()
        elif active == 2:
            self._set_career_open_state()
        else:
            self.open_button.configure(state="normal" if self.tree.selection() else "disabled")

    def _set_company_open_state(self) -> None:
        selection = self.company_tree.selection()
        company = self.company_by_iid.get(selection[0]) if selection else None
        self.open_button.configure(state="normal" if company and company.get("website") else "disabled")

    def _set_career_open_state(self) -> None:
        selection = self.career_tree.selection()
        company = self.career_by_iid.get(selection[0]) if selection else None
        jobs = load_career_jobs(self.config.database_path, company["id"]) if company else []
        self.open_button.configure(state="normal" if jobs and jobs[0].get("source_url") else "disabled")

    def reload_from_database(self) -> None:
        self.projects = load_projects(self.config.database_path)
        languages = sorted({str(row["language"]) for row in self.projects if row.get("language")})
        current = self.language_var.get()
        self.language_box.configure(values=("全部语言", *languages))
        if current not in ("全部语言", *languages):
            self.language_var.set("全部语言")
        self.total_value.configure(text=f"{len(self.projects):,}")
        self._update_last_run()
        self.apply_filters()
        self.reload_companies()
        self.reload_career()

    def reload_companies(self) -> None:
        self.companies = load_company_cards(self.config.database_path)
        regions = sorted({str(row["region"]) for row in self.companies if row.get("region")})
        current = self.company_region_var.get()
        self.company_region_box.configure(values=("全部市场", *regions))
        if current not in ("全部市场", *regions):
            self.company_region_var.set("全部市场")
        self.company_total_value.configure(text=f"{len(self.companies):,}")
        self.company_signal_value.configure(
            text=f"{sum(int(row.get('signal_count_7d') or 0) for row in self.companies):,}"
        )
        self.company_region_value.configure(text=f"{len(regions):,}")
        self.apply_company_filters()

    def apply_company_filters(self) -> None:
        query = self.company_search_var.get().strip().lower()
        region = self.company_region_var.get()
        visible: list[dict] = []
        for company in self.companies:
            corpus = " ".join(
                str(company.get(key) or "")
                for key in ("name", "name_zh", "canonical_domain", "sector", "stage", "description_zh")
            ).lower()
            if query and query not in corpus:
                continue
            if region != "全部市场" and company.get("region") != region:
                continue
            visible.append(company)
        self.visible_companies = visible
        self._render_company_table()

    def _render_company_table(self) -> None:
        selected_id = None
        selection = self.company_tree.selection()
        if selection and selection[0] in self.company_by_iid:
            selected_id = self.company_by_iid[selection[0]]["id"]
        self.company_tree.delete(*self.company_tree.get_children())
        self.company_by_iid.clear()
        selected_iid = None
        for rank, company in enumerate(self.visible_companies, 1):
            iid = f"company-{company['id']}"
            display_name = company.get("name_zh") or company["name"]
            if company.get("name_zh") and company["name"] != company["name_zh"]:
                display_name = f"{company['name_zh']} · {company['name']}"
            self.company_tree.insert(
                "", "end", iid=iid,
                values=(
                    f"#{rank}", display_name, company.get("region") or "全球",
                    company.get("sector") or "待分类", f"{float(company.get('heat_score') or 0):.1f}",
                    f"{float(company.get('confidence_score') or 0):.0f}%",
                    f"{int(company.get('signal_count_7d') or 0)} / {int(company.get('signal_count_30d') or 0)}",
                ),
            )
            self.company_by_iid[iid] = company
            if company["id"] == selected_id:
                selected_iid = iid
        if selected_iid:
            self.company_tree.selection_set(selected_iid)
            self.company_tree.see(selected_iid)

    def _on_company_select(self, _event: object = None) -> None:
        selection = self.company_tree.selection()
        if not selection:
            self._set_company_open_state()
            return
        company = self.company_by_iid.get(selection[0])
        if not company:
            return
        self._set_company_open_state()
        with connect(self.config.database_path) as conn:
            products = conn.execute(
                "SELECT name,name_zh,category FROM products WHERE company_id=? ORDER BY name", (company["id"],)
            ).fetchall()
        product_text = "、".join(
            (row["name_zh"] or row["name"]) + (f"（{row['category']}）" if row["category"] else "")
            for row in products
        ) or "尚未录入"
        timeline = load_company_timeline(self.config.database_path, company["id"], 12)
        if timeline:
            signal_lines = []
            for signal in timeline:
                try:
                    published = datetime.fromisoformat(signal["published_at"]).astimezone().strftime("%m-%d %H:%M")
                except (TypeError, ValueError):
                    published = str(signal.get("published_at") or "未知时间")[:16]
                signal_lines.append(
                    f"• [{signal['source']} · {published}] {signal.get('title_zh') or signal['title']}\n"
                    f"  {signal.get('summary_zh') or signal['source_url']}"
                )
            timeline_text = "\n\n".join(signal_lines)
        else:
            timeline_text = "暂无匹配的公开信号；公司已进入监测名单，后续更新会持续积累。"
        detail = (
            f"{company.get('description_zh') or '暂无中文简介。'}\n\n"
            f"市场：{company.get('region') or '全球'}\n"
            f"赛道：{company.get('sector') or '待分类'}\n"
            f"阶段：{company.get('stage') or '未知'}\n"
            f"官网：{company.get('website') or '未录入'}\n"
            f"产品：{product_text}\n\n"
            f"机会热度：{float(company.get('heat_score') or 0):.1f} / 100\n"
            f"信号可信度：{float(company.get('confidence_score') or 0):.0f}%\n"
            f"7 日信号：{int(company.get('signal_count_7d') or 0)}\n"
            f"30 日信号：{int(company.get('signal_count_30d') or 0)}\n\n"
            f"最近公开信号\n{timeline_text}"
        )
        self.company_detail_title.configure(text=company.get("name_zh") or company["name"])
        self.company_detail_text.configure(state="normal")
        self.company_detail_text.delete("1.0", "end")
        self.company_detail_text.insert("1.0", detail)
        self.company_detail_text.configure(state="disabled")

    def open_selected_company(self) -> None:
        selection = self.company_tree.selection()
        if not selection:
            return
        company = self.company_by_iid.get(selection[0])
        if company and company.get("website"):
            webbrowser.open(company["website"])

    def reload_career(self) -> None:
        self.career_companies = load_career_companies(self.config.database_path)
        self.career_total_value.configure(text=f"{len(self.career_companies):,}")
        self.career_verified_value.configure(
            text=f"{sum(1 for row in self.career_companies if row.get('evidence_grade') == 'A'):,}"
        )
        self.career_target_value.configure(
            text=f"{sum(1 for row in self.career_companies if row.get('work_mode') in {'深圳本地', '中国远程'}):,}"
        )
        self.apply_career_filters()

    def apply_career_filters(self) -> None:
        query = self.career_search_var.get().strip().lower()
        mode = self.career_mode_var.get()
        stage_filter = self.career_stage_var.get()
        grade = self.career_grade_var.get()
        visible: list[dict] = []
        for company in self.career_companies:
            corpus = " ".join(str(company.get(key) or "") for key in (
                "name", "name_zh", "location", "funding_stage", "founders", "core_product",
                "differentiation", "growth_signals", "recommendation", "primary_job",
            )).lower()
            if query and query not in corpus:
                continue
            if mode != "全部办公方式" and company.get("work_mode") != mode:
                continue
            stage = str(company.get("funding_stage") or "").lower()
            is_early = any(x in stage for x in ("seed", "pre-a", "series a", "a轮", "天使")) and "b轮" not in stage
            if stage_filter == "Seed–Series A" and not is_early:
                continue
            if stage_filter == "融资待核实" and "待核实" not in stage:
                continue
            if stage_filter == "阶段不匹配" and not any(x in stage for x in ("b轮", "不适用", "成熟")):
                continue
            if grade != "全部证据等级" and company.get("evidence_grade") != grade:
                continue
            visible.append(company)
        self.visible_career_companies = visible
        self._render_career_table()

    def _render_career_table(self) -> None:
        self.career_tree.delete(*self.career_tree.get_children())
        self.career_by_iid.clear()
        for rank, company in enumerate(self.visible_career_companies, 1):
            iid = f"career-{company['id']}"
            self.career_tree.insert(
                "", "end", iid=iid,
                values=(
                    f"#{rank}", company.get("name_zh") or company["name"], company.get("funding_stage") or "待核实",
                    company.get("work_mode") or "待核实", company.get("primary_job") or "暂无目标岗位",
                    company.get("evidence_grade") or "C", f"{float(company.get('fit_score') or 0):.0f}",
                ),
            )
            self.career_by_iid[iid] = company

    def _on_career_select(self, _event: object = None) -> None:
        selection = self.career_tree.selection()
        if not selection:
            self._set_career_open_state()
            return
        company = self.career_by_iid.get(selection[0])
        if not company:
            return
        jobs = load_career_jobs(self.config.database_path, company["id"])
        self._set_career_open_state()
        if jobs:
            job_text = "\n\n".join(
                f"• {job['title']}\n  地点：{job.get('location') or '待核实'}\n"
                f"  远程限制：{job.get('remote_scope') or '待核实'}\n"
                f"  证据：{job.get('source_name') or '待核实'}｜{job.get('status') or '待核实'}\n"
                f"  链接：{job['source_url']}" for job in jobs
            )
        else:
            job_text = "暂无已核实的目标岗位。"
        detail = (
            f"匹配评分：{float(company.get('fit_score') or 0):.0f} / 100\n"
            f"招聘证据：{company.get('evidence_grade')} 级｜{company.get('verification_status')}\n"
            f"最后核实：{company.get('verified_at') or '待核实'}\n\n"
            f"工作地点：{company.get('location') or '待核实'}\n"
            f"办公方式：{company.get('work_mode') or '待核实'}\n"
            f"地域限制：{company.get('remote_scope') or '待核实'}\n\n"
            f"融资\n轮次：{company.get('funding_stage') or '待核实'}\n"
            f"金额：{company.get('funding_amount') or '待核实'}\n"
            f"日期：{company.get('funding_date') or '待核实'}\n"
            f"来源：{company.get('funding_source') or '待核实'}\n"
            f"来源链接：{company.get('funding_source_url') or '待核实'}\n\n"
            f"创始团队\n{company.get('founders') or '待核实'}\n\n"
            f"核心产品\n{company.get('core_product') or '待核实'}\n\n"
            f"差异化优势\n{company.get('differentiation') or '待核实'}\n\n"
            f"增长信号\n{company.get('growth_signals') or '待核实'}\n\n"
            f"招聘岗位\n{job_text}\n\n"
            f"主要风险\n{company.get('risks') or '待核实'}\n\n"
            f"推荐理由\n{company.get('recommendation') or '待核实'}"
        )
        self.career_detail_title.configure(text=company.get("name_zh") or company["name"])
        self.career_detail_text.configure(state="normal")
        self.career_detail_text.delete("1.0", "end")
        self.career_detail_text.insert("1.0", detail)
        self.career_detail_text.configure(state="disabled")

    def open_selected_career(self) -> None:
        selection = self.career_tree.selection()
        if not selection:
            return
        company = self.career_by_iid.get(selection[0])
        if not company:
            return
        jobs = load_career_jobs(self.config.database_path, company["id"])
        url = jobs[0].get("source_url") if jobs else company.get("website")
        if url and url != "待核实":
            webbrowser.open(url)

    def _update_last_run(self) -> None:
        with connect(self.config.database_path) as conn:
            row = conn.execute(
                "SELECT finished_at, status FROM collection_runs WHERE status='complete' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if not row or not row["finished_at"]:
            text = "尚未采集"
        else:
            stamp = datetime.fromisoformat(row["finished_at"])
            text = stamp.astimezone().strftime("%m-%d %H:%M")
        self.updated_value.configure(text=text)

    def _auto_refresh_on_launch(self) -> None:
        with connect(self.config.database_path) as conn:
            rows = conn.execute(
                """SELECT source,MAX(finished_at) finished_at FROM collection_runs
                   WHERE status='complete' AND source IN ('github','market') GROUP BY source"""
            ).fetchall()
        today = datetime.now().astimezone().date()
        updated_sources = {
            row["source"] for row in rows
            if row["finished_at"] and datetime.fromisoformat(row["finished_at"]).astimezone().date() == today
        }
        if updated_sources == {"github", "market"}:
            self.status_var.set("今日两类数据均已更新；如需再次检查，可点击“更新全部”。")
            return
        self.refresh_from_github()

    def apply_filters(self) -> None:
        query = "" if self.search_is_placeholder else self.search_var.get().strip().lower()
        language = self.language_var.get()
        visible: list[dict] = []
        for project in self.projects:
            summary, categories = chinese_overview(project)
            corpus = " ".join(
                [
                    str(project.get("full_name") or ""),
                    str(project.get("description") or ""),
                    str(project.get("matched_keywords_json") or ""),
                    str(project.get("topics_json") or ""),
                    summary,
                    *categories,
                ]
            ).lower()
            if query and query not in corpus:
                continue
            if language != "全部语言" and project.get("language") != language:
                continue
            visible.append(project)
        self.visible_projects = visible
        self.visible_value.configure(text=f"{len(visible):,}")
        self._render_table()

    def _show_search_placeholder(self) -> None:
        if self.search_var.get():
            return
        self.search_is_placeholder = True
        self.search_entry.configure(fg=MUTED)
        self.search_var.set(self.search_placeholder)

    def _on_search_focus_in(self, _event: object = None) -> None:
        if not self.search_is_placeholder:
            return
        self.search_is_placeholder = False
        self.search_var.set("")
        self.search_entry.configure(fg=TEXT)

    def _on_search_focus_out(self, _event: object = None) -> None:
        if not self.search_var.get().strip():
            self._show_search_placeholder()

    def _render_table(self) -> None:
        selected_name = None
        selection = self.tree.selection()
        if selection and selection[0] in self.project_by_iid:
            selected_name = self.project_by_iid[selection[0]]["full_name"]
        self.tree.delete(*self.tree.get_children())
        self.project_by_iid.clear()
        selected_iid = None
        for rank, project in enumerate(self.visible_projects, 1):
            growth7 = "积累中" if project["growth_7d"] is None else f"+{project['growth_7d']:,}"
            growth30 = "积累中" if project["growth_30d"] is None else f"+{project['growth_30d']:,}"
            iid = f"repo-{project['id']}"
            self.tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    f"#{rank}",
                    project["full_name"],
                    f"{project['trend_score']:.1f}",
                    f"{project['current_stars']:,}",
                    growth7,
                    growth30,
                    project["language"] or "未知",
                ),
            )
            self.project_by_iid[iid] = project
            if project["full_name"] == selected_name:
                selected_iid = iid
        if selected_iid:
            self.tree.selection_set(selected_iid)
            self.tree.see(selected_iid)

    def _on_select(self, _event: object = None) -> None:
        selection = self.tree.selection()
        if not selection:
            self.open_button.configure(state="disabled")
            return
        project = self.project_by_iid.get(selection[0])
        if not project:
            return
        self.open_button.configure(state="normal")
        summary, categories = chinese_overview(project)
        topics = json.loads(project.get("topics_json") or "[]")
        keywords = json.loads(project.get("matched_keywords_json") or "[]")
        growth7 = "历史积累中" if project["growth_7d"] is None else f"+{project['growth_7d']:,} Star"
        growth30 = "历史积累中" if project["growth_30d"] is None else f"+{project['growth_30d']:,} Star"
        detail = (
            f"{summary}\n\n"
            f"方向：{'、'.join(categories)}\n"
            f"技术语言：{project['language'] or '未知'}\n"
            f"许可证：{project['license'] or '未声明'}\n"
            f"维护主体：{'组织' if project['owner_type'] == 'Organization' else '个人开发者'}\n"
            f"创建时间：{project['created_at'][:10]}\n"
            f"最近提交：{(project['pushed_at'] or '未知')[:10]}\n\n"
            f"Stars：{project['current_stars']:,}\n"
            f"Forks：{project['current_forks']:,}\n"
            f"开放 Issue：{project['open_issues']:,}\n"
            f"7 日增长：{growth7}\n"
            f"30 日增长：{growth30}\n"
            f"趋势评分：{project['trend_score']:.2f} / 100\n\n"
            f"Topics：{'、'.join(topics) if topics else '无'}\n"
            f"命中关键词：{'、'.join(keywords) if keywords else '无'}\n\n"
            f"英文原始简介：\n{project['description'] or '项目没有提供简介'}"
        )
        self.detail_title.configure(text=project["full_name"])
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        self.detail_text.insert("1.0", detail)
        self.detail_text.configure(state="disabled")

    def open_selected(self) -> None:
        if hasattr(self, "notebook"):
            active = self.notebook.index(self.notebook.select())
            if active == 1:
                self.open_selected_company()
                return
            if active == 2:
                self.open_selected_career()
                return
        selection = self.tree.selection()
        if not selection:
            return
        project = self.project_by_iid.get(selection[0])
        if project:
            webbrowser.open(project["html_url"])

    def refresh_from_github(self) -> None:
        if self.worker and self.worker.is_alive():
            self.status_var.set("项目及公司 / 产品数据正在更新，请稍候……")
            return
        recent = self._recent_success(minutes=2)
        if recent:
            self.status_var.set(
                f"刚刚已在 {recent.astimezone().strftime('%H:%M')} 更新。为避免公开接口限额，请稍后再试。"
            )
            return
        self.refresh_button.configure(state="disabled")
        self.status_var.set("正在更新 GitHub 项目，以及国内外公司 / 产品公开信号……")
        self.progress.start(12)
        self.worker = threading.Thread(target=self._collect_worker, daemon=True)
        self.worker.start()

    def _recent_success(self, minutes: int) -> datetime | None:
        with connect(self.config.database_path) as conn:
            row = conn.execute(
                "SELECT finished_at FROM collection_runs WHERE status='complete' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if not row or not row["finished_at"]:
            return None
        finished = datetime.fromisoformat(row["finished_at"])
        age = datetime.now(finished.tzinfo) - finished
        return finished if age.total_seconds() < minutes * 60 else None

    def _collect_worker(self) -> None:
        result: dict[str, object] = {"errors": []}
        try:
            result["github"] = collect_github(self.config)
        except Exception as exc:  # one source must not block the other
            result["errors"].append(f"GitHub: {exc}")
        try:
            result["market"] = collect_market(self.config)
        except Exception as exc:
            result["errors"].append(f"公司信号: {exc}")
        if "github" in result or "market" in result:
            self.events.put(("success", result))
        else:
            self.events.put(("error", "；".join(result["errors"])))

    def _drain_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                self.progress.stop()
                self.refresh_button.configure(state="normal")
                if kind == "success":
                    result = payload if isinstance(payload, dict) else {}
                    self.reload_from_database()
                    github_result = result.get("github") if isinstance(result.get("github"), dict) else {}
                    market_result = result.get("market") if isinstance(result.get("market"), dict) else {}
                    remaining = github_result.get("rate_limit_remaining")
                    suffix = f"，API 剩余额度 {remaining}" if remaining is not None else ""
                    errors = list(result.get("errors") or [])
                    errors.extend(market_result.get("source_errors") or [])
                    message = (
                        f"更新完成：处理 {github_result.get('repositories', 0)} 个项目，"
                        f"新增 {market_result.get('signals', 0)} 条公司信号{suffix}。"
                    )
                    if errors:
                        message += f" 部分来源暂不可用（{len(errors)} 项），本地数据不受影响。"
                    self.status_var.set(message)
                else:
                    error_text = str(payload)
                    if "rate limited" in error_text.lower():
                        reset_match = re.search(r"epoch\s+(\d+)", error_text)
                        reset_hint = "稍后"
                        if reset_match:
                            reset_time = datetime.fromtimestamp(int(reset_match.group(1))).astimezone()
                            reset_hint = reset_time.strftime("%H:%M")
                        self.status_var.set(
                            f"GitHub 匿名额度暂时用完，将在 {reset_hint} 后恢复；当前仍显示最近一次成功数据。"
                        )
                    else:
                        self.status_var.set(f"自动更新失败，已继续显示本地数据：{error_text}")
                        messagebox.showwarning(
                            "更新未完成",
                            f"自动更新暂时失败。现有本地数据仍可正常使用。\n\n{error_text}",
                            parent=self.root,
                        )
        except queue.Empty:
            pass
        self.root.after(250, self._drain_events)


def main() -> None:
    config = load_config("config.json")
    init_db(config.database_path)
    seed_career_data(config.database_path)
    root = tk.Tk()
    OpportunityRadarApp(root, config)
    root.mainloop()


if __name__ == "__main__":
    main()

