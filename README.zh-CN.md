# AI / Developer Tools Opportunity Radar

一个可运行的本地机会雷达：一条管线监测 GitHub 新兴开源项目，另一条管线监测国内外热门公司、产品和产业信号。两类数据在桌面应用中分开展示，并统一保存在本地 SQLite。

## 桌面应用（推荐）

Windows 直接双击 `outputs/启动机会雷达.cmd`。桌面窗口会立即显示已有本地数据，并在后台自动刷新 GitHub 与公司 / 产品信号；更新完成后列表会自动重载。窗口内也可以点击“更新全部”。

也可以从命令行启动：

```powershell
python -m radar.desktop
```

桌面版不依赖网页服务或浏览器，也不需要安装额外 Python 包。

## 功能

- 按可配置关键词搜索最近创建的 GitHub 项目
- 使用 GitHub repository ID 去重，同一天重复运行会更新同一快照
- SQLite 保存项目、每日指标快照和采集运行记录
- 7/30 日 Star 真实增量（基于本地快照；首次运行不会伪造历史）
- 趋势分综合增长、项目年龄下的 Star 速度、最近活跃度和关键词命中
- 支持搜索、语言筛选、JSON API 和健康检查
- 原生 Windows 桌面界面，打开时自动刷新且不会阻塞窗口
- 独立“公司 / 产品”页：中文简介、国内/国际筛选、产品清单、热度、可信度及信号时间线
- 独立“AI 初创求职”页：深圳 / 中国远程、Seed–Series A、招聘证据等级筛选
- 求职档案展示融资轮次、金额、日期与来源，创始团队、产品优势、增长信号、岗位链接、风险与推荐理由
- Hacker News 官方 API 与 GDELT 新闻索引采集；同一信号、公司别名和产品自动去重
- 公司信号按日保存评分快照，综合 7/30 日信号、来源多样性、时效和互动量
- SEC EDGAR 与官方 RSS/Atom 预留合规连接器，未配置时不会发起请求
- X 数据源只有授权 API 的扩展接口，默认关闭且不做网页抓取
- 仅使用 Python 标准库，无需安装第三方依赖

## 1. 开始运行

需要 Python 3.11+。

```powershell
Copy-Item config.example.json config.json
python -m radar init-db
python -m radar collect-all
python -m radar serve
```

浏览器打开 <http://127.0.0.1:8787>。

建议设置 GitHub token，以获得更高的 API 限额：

```powershell
$env:GITHUB_TOKEN = "你的 fine-grained token"
python -m radar collect
```

Token 只需要读取公开仓库的能力，不要把 token 写进配置文件或提交到版本库。

### 无网络演示

想先查看完整界面和增长数据，可以写入三条虚构 demo 数据：

```powershell
python -m radar seed-demo
python -m radar serve
```

## 2. 配置

编辑 `config.json`：

- `keywords`：逐个执行的发现主题，如 `ai agent`、`mcp server`
- `discovery_days`：只发现最近多少天创建的仓库
- `min_stars`：过滤噪声的最低 Star 数
- `max_results_per_keyword`：控制请求与数据量
- `refresh_existing_limit`：每天优先刷新多少个已跟踪项目，保证增长曲线持续更新
- `excluded_topics`：排除教程、列表等类型
- `database_path`、Dashboard 地址和端口
- `market.companies`：重点公司、中文名、别名、地区、赛道、产品及中文简介
- `market.hacker_news`、`market.gdelt`：公开信号源的开关和每次采集上限
- `market.sec`：SEC 公司 CIK；启用前必须填写可联系的 `user_agent`
- `market.official_feeds`：获准使用的政府、交易所、公司公告 RSS/Atom 地址

`config.json` 首次执行命令时也会自动从示例生成。

## 3. 每日采集

手动运行：

```powershell
python run_daily.py
```

Windows 可在“任务计划程序”中新建每日任务，程序设为 Python 的绝对路径，参数设为 `run_daily.py`，起始目录设为本项目目录。Linux/macOS 可用 cron：

```cron
15 8 * * * cd /absolute/path/to/project && /usr/bin/python3 run_daily.py >> data/collector.log 2>&1
```

Dashboard 不必常驻才能采集；它只读取相同的 SQLite 数据库。

也可以分别运行：

```powershell
python -m radar collect          # 只更新 GitHub
python -m radar collect-market   # 只更新公司 / 产品信号
```

## 公司 / 产品信号说明

第一阶段默认收录一组国内外 AI、开发者工具与机器人公司作为观察名单。采集器会把公司名称、中文名、域名和别名归并为同一实体；Hacker News 中新出现且有独立官网的 Show HN 产品也可自动进入待验证名单。

公司机会热度为 0–100 分，重点考虑最近 7/30 日有效信号、融资/发布/合作等信号类型、来源多样性、发布时间和公开互动量。可信度表示证据覆盖情况，不等同于投资评级。首次运行没有信号的观察公司会保留 15% 的基础可信度，但不会伪造热度。

默认没有启用 Product Hunt：其 API 使用受到授权和商业用途条款约束。本项目不使用网页抓取绕过限制；如获得正式授权，可按现有数据源接口接入。国内政府采购、交易所等来源同样只应配置其明确许可的官方接口或订阅源。

## AI 初创求职说明

“AI 初创求职”页与市场热度页分开。首批候选重点覆盖深圳本地或可能支持中国境内远程的 AI 公司，目标岗位包括 Product Manager、Founding PM、Product Lead 和 Head of Product。

招聘证据分级：

- `A`：公司官网或官方 ATS 岗位页面可以访问
- `B`：近期第三方招聘页或高校就业材料，需要向公司二次确认
- `C`：只有公司观察价值，尚无可验证的目标岗位

融资、创始人、地域限制或岗位状态没有可靠来源时一律显示“待核实”。“远程”不自动等于允许中国境内办公；“Product Marketing Manager”“Product Engineer”和“项目经理”也不会被伪装成传统产品经理。已到 B 轮或成熟集团的边界候选会保留作比较，但在评分中降权。

内置候选资料位于 `radar/career_data.json`，每条资料包含最后核实日期与来源链接。桌面应用启动时会幂等更新 SQLite，不会重复生成公司或岗位。

## 4. 趋势分

总分 0–100：

- 35%：7 日 Star 增量
- 20%：30 日 Star 增量
- 20%：Star / 项目年龄的速度
- 15%：最近 push 活跃度
- 10%：关键词覆盖

增长项使用对数缩放，避免单个超大项目完全压制早期项目。真实 7 日分需要至少保留 7 天快照，30 日同理；数据不足时数据库为 `NULL`，Dashboard 显示“积累中”。

## 5. 接口

- `GET /`：Dashboard
- `GET /api/projects?q=agent&language=Python`：项目 JSON
- `GET /healthz`：健康检查

## GitHub API 限制

- 未认证请求目前是每小时 60 次核心 API 限额；普通个人 token 目前通常是每小时 5,000 次。Search API 还有独立且更严格的限额。
- 实际额度取决于 token、GitHub App、账户和组织策略；响应头中的 `X-RateLimit-*` 是当次请求的权威信息。GitHub 也可能施加会变化的 secondary rate limit。
- Search API 最多返回一个查询的前 1,000 条结果，并可能在仓库刚创建或更新后存在索引延迟。
- 当前实现对每个关键词发起搜索请求。关键词很多时应降低每词结果数、拆分运行时间，或使用 GitHub App。
- 7/30 日增长来自本地每日快照，不批量分页拉取 stargazer 历史，因此更省 API 请求，也不会声称拥有首次运行前的历史。

## X 扩展

`radar/sources/x_source.py` 定义了扩展点。默认 `enabled: false`，不会抓取 x.com。要启用，需实现官方 X API 或其他有授权的数据提供商适配器，并处理凭证、限额、内容许可与删除同步；在没有适配器时强制启用会明确报错。

## 验证

```powershell
python -m unittest discover -s tests -v
python -m compileall -q radar tests run_daily.py
```

