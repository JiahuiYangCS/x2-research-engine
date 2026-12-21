# X2 Research Engine 对接契约 v1.0

## 安装与配置

Python 3.11+。Windows 解压运行 `01_INSTALL.bat` 和 `02_CONFIG.bat`，也可 `pip install x2_research_engine-0.3.1-py3-none-any.whl` 并运行 `x2-research config`。密钥从用户目录 `~/.x2-research/.env` 或系统环境读取。经销商及公开网页需要 Tavily 和文本模型（已配 DeepSeek 时优先使用 DeepSeek，否则使用 Gemini），Exa、SearXNG、Brave、Vane 可选用于扩展网页发现，Hunter 用于补充和验证邮箱。YouTube 内容需要 YouTube Data API，文本模型负责语义匹配，Gemini 用于直接视频理解。已有导出数据的同事直接读 JSON，可以跳过安装和密钥配置。

## 通用问答 search

传入 task_type 为 search 和非空 question（1–1500 字符）。可选 rounds（1–4，默认 3）、max_calls（1–150，默认 45）、use_vane（默认 false）、allowed_domains 和 blocked_domains（每组最多 40 个域名，排除优先）。候选页面在提取前过滤，域名限制不约束第三方搜索服务内部请求。Tavily 和 Exa 至少配置一个，另需 DeepSeek 或 Gemini。接口支持 Python、MCP run_research、CLI search 和 run、Web 联网问答。

独立输出模式见 [search_answer.schema.json](schemas/search_answer.schema.json)。OUTPUT/search/{job_id}/ 下保存 request.json、research_trace.json 和 answer.json。answer 是带编号的回答，items 包含 text 和 citations，citations[].page 从 1 开始，对应 sources[page-1]。sources 含所有读到的去重页面，未引用页不作为答案依据。gaps 是尚未解答的部分。缺少可核验结论时返回 failed 和空答案，有结果但存在缺口或错误时返回 partial。MCP 不返回本地绝对路径。该任务不进入经销商和内容归档。

## C 版 Sales Agent

business 请求可加 agent 对象，见 [示例](examples/sales.json)。未传或为空时使用旧工作流。country 和 industry 是结构化主条件，goal 是 1–500 字的调研目标。rounds 为 1–4，默认 3。max_calls 为 1–150，默认 45，按本进程实际发出的 HTTP 请求计数，含重试、模型、搜索、正文和邮箱。Vane 在服务内部的请求不计入。allowed_domains 和 blocked_domains 为可选域名数组，各最多 40 项，对候选官网和子域名生效，排除优先，不限制第三方服务内部检索。智能体每轮最多三条新查询、六个候选域名，如需更多可分批运行。

Python 调用 run_research(request)，CLI 用 run examples/sales.json --json，MCP 用 find_distributors 或 run_research。仅实查触发规划。实查重新读取官网，only_new 仍跳过既有公司。结果保留 v1，stats 增加 agent_rounds、agent_queries、agent_stop、multi_page_dealers。停止原因包括 target_reached、round_limit、call_limit、no_new_query。上游应判断 status 和 errors，不能只看计数。

有收录时用 manifest.files 定位 sales_evidence.json，通过 company_id 关联 dealers.json。每条包含 round、discovered_by、pages 及 citations，引用包含 url、quote、supports（market 当地经营，sales 产品销售）。多页可能来自同一个网站。MCP 返回清单和结构化结果，原文证据文件在服务端，跨机器需共享输出目录或由宿主应用传递。不要将模拟结果写入真实 CRM。

## 标准输入

[ResearchRequest Schema](schemas/research_request.schema.json) 以 `task_type` 路由。

| 字段 | 默认与含义 |
| --- | --- |
| `task_type` | 必填，`business` 或 `content` |
| `limit`, `notes` | 单次上限默认 10 条，范围 1–25。可选检索说明，最多 1000 字符，勿填密钥 |
| `only_new` | 可选布尔值，API 默认 false。true 跳过同一输出目录、同一市场和行业或同一主题里已导出的结果。Mock 与 Live 各自去重 |
| `country`, `industry` | Business，双字母国家码 `JP`，行业 `FPV drone` |
| `business_type` | Business，`all/dealer/distributor/agent/wholesaler/retailer` |
| `find_email`, `verify_email` | Business，均默认 true。验证依赖 Hunter |
| `topic`, `platform` | Content，`FPV drone`，`youtube/web/all` |
| `days` | Content，7/30/90 天，默认 30 |
| `content_type` | Content，`all/long_video/short_video/article/discussion` |
| `analyze_top` | Content，默认 3，上限 25，可设 0。网页界面默认 10 |

```json
{"task_type":"business","country":"JP","limit":2}
```

```python
from x2_research import run_research

result = run_research({"task_type": "content", "topic": "FPV drone", "limit": 2}, mock=True)
print(result.status, result.output_dir, result.payload()["briefs"])
```

```sh
x2-research run INPUT/request.json --mock --json
x2-research business --country JP --limit 2 --mock --json
x2-research content --days 30 --limit 2 --analyze-top 1 --mock --json
```

MCP 启动命令为 `x2-research-mcp`，也可用 `--transport streamable-http`。工具参数例 `run_research({"request":{"task_type":"business","country":"JP","limit":2},"mock":true})`。另外两个工具叫 `find_distributors`、`discover_content`，`request` 部分接受相应专用模型。MCP 返回结果、相对文件名和视频 briefs 数据。CLI 的 `--json` 只向 stdout 输出 JSON，进度在 stderr。默认 Live，离线必须显式传 `mock=true` 或 `--mock`。

## 标准输出

网页的「上下游对接」和 TUI 主菜单 6 提供常用命令。网页的「结果与导出」和 TUI 主菜单 4 用来找任务文件。

Job 目录包括原始标准化输入 `request.json`、[manifest.json](schemas/manifest.schema.json) 与对应数据文件。所有路径相对 job 目录。Manifest 的 `schema_version` 是契约版本，`job_id` 是此次运行 UUID，`task_type` 是请求类型，`status` 表示整体结果，`result_count` 是实际有效记录数，`files` 是逻辑名到文件名的索引，`is_mock` 区分演示和真实数据，`errors` 是安全诊断列表。若无法落盘，CLI/Python/MCP 会返回输出错误。

新版任务可附 `research_trace.json`，按 `sequence` 记录本地步骤和实际发出的 API 请求。每条含开始时间（相对检索启动的秒数）、操作与状态；HTTP 请求还可含服务商、完成时间、HTTP 状态码。记录仅使用操作名，不存请求参数、密钥或第三方响应。

| 状态 | 退出码 | 处理方式 |
| --- | --- | --- |
| success | 0 | 请求完成 |
| partial | 2 | 保留实际有效结果，查看缺量和步骤错误 |
| failed | 1 | 参数、配置、服务错误或空结果。读取 `errors` |
| cancelled | 130 | 用户中断，保留已完成的记录 |

开启 `only_new` 时，找到的结果少于上限仍可以是成功。若整轮正常完成但没有新记录，返回 `status=success`、空的 `items`、`result_count=0` 与 `stats.discovery_outcome=no_new_results`，下游可以直接跳过。收到 `collection_busy` 表示同一范围已有增量任务，待它结束再重试。保持同一个 `output_dir` 才能复用历史。普通模式仍保留原有状态含义。

结果文件都是 envelope，字段为 `schema_version`、`job_id`、`task_type`、`status`、`collected_at`（UTC ISO 时间）、`items`、`errors`、`stats`、`is_mock`。错误有 `code`、可空的 `provider`、`message`。Stats 可能包含请求值、结果数、provider 请求次数、YouTube 搜索与详情调用次数、分析次数和数据刷新期限。CSV 采用 UTF-8 BOM，嵌套字段存为 JSON 字符串。供代码消费时优先 JSON。

### Email Marketing

文件是 [dealers.json](schemas/dealers.schema.json)。`company_id` 是按域名生成的稳定标识，`name/country/website/business_type` 是企业名称、市场、官网、类型。`size_level` 为公开证据评级，`size_evidence` 含 metric、count、quote、source_url，缺失为 null。`email` 为可空的通用商务地址，`email_status` 可为 verified、risky、catch_all、invalid、unknown、unverified、not_found。`email_source_urls` 是邮箱来源，`contact_url/phone` 是可空联系方式，`brands` 为出现在来源里的代理品牌，`source_urls` 为官方证据，`collected_at` 为采集时间。

实查任务有经销商结果时可附 `dealer_activity.json`，其中的 `items` 按 `company_id` 关联经销商。收录近一年内有明确日期、来源和原文的运营动态，分别写入 `published_on`、`source_url` 和 `quote`。未找到证据时该公司没有对应记录。

新版经销商任务通过 `dealer_candidates.json` 按域名保存候选状态、原因和观察时间。重复查看同一市场和行业的结果时，应用从已保存任务合并累计名单。关闭「只返回新发现」时，优先复用七天内已核验且符合企业类型、补充要求和邮箱设置的记录。相同检索条件下，最近一天已核验为不符合的候选可跳过重复取页和模型核验。

```sh
python examples/read_dealers.py examples/dealers_sample.json
```

### AI Video Generation

文件是 [content.json](schemas/content.schema.json) 与 [briefs.json](schemas/briefs.schema.json)。`content_id` 为规范 URL 对应的稳定标识，`platform/content_type/title/url/creator/description` 分别是平台、内容类型、标题、链接、作者、简介。`published_at` 为发布日期。`views/likes/comments/duration_seconds/channel_id/thumbnail_url` 来自可用平台数据，缺失为 null。`topic` 为任务主题，`source_urls/collected_at` 记录出处与采集时间。`analysis_status` 为 not_analyzed、metadata_only 或 video_analyzed。

Briefs 按 `content_id` 关联，记录 `url`、`topic`、`analysis_status`，以及 `hook` 开场、`visual_style` 视觉风格、`camera_techniques` 摄影手法、`editing_style` 剪辑、`audio_style` 声音、`narrative_structure` 叙事、`key_moments` 时间戳与观察、`product_presentation` 产品展示、`potential_appeal` 可能的吸引点、`creative_insights` 观察与 `original_content_ideas` 原创方向。metadata_only 的视听与时间戳字段留空。两份文件的 `job_id` 必须相同。有的内容记录可能未生成 brief。

```sh
python examples/read_content.py examples/content_sample.json examples/briefs_sample.json
```
