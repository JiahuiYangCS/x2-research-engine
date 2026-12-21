# X2 Research Engine C

[工程手册 PDF](docs/Research-Agent-C.pdf) · [本地搜索服务](README_SEARCH_TOOLS.md) · [示例输入](examples/sales.json)

## 通用联网问答

打开 [联网问答](http://127.0.0.1:8503/?mode=search)，输入问题。无需指定国家、行业或内容平台。配置 DeepSeek 或 Gemini，并至少配置 Tavily、Exa 中的一个。实查消耗 API 额度。离线示例只展示输出格式。

命令行可执行 x2-research run examples/search.json --json 或 x2-research search "比较 Python 浅复制和深复制" --allow docs.python.org --json 。Python 和 MCP 调用 run_research，输入见 [示例](examples/search.json)。调研结果位于 OUTPUT/search/任务编号/answer.json，逐条引文通过 page 从 1 开始关联 sources。完整约定见 [接口文档](INTERFACE.md)。

## 经销商检索

在经销商页面选择目标国家与行业，填写一句话调研目标即启用多轮实查。留空保留原检索流程。配置过原生服务的 Windows 电脑双击 `07_START_AGENT_C.bat`，浏览器打开 http://127.0.0.1:8503 。普通安装仍可按下文使用 04 启动。

```powershell
.\.venv\Scripts\x2-research.exe run examples/sales.json --json
.\.venv\Scripts\x2-research.exe business --country ES --industry "FPV drone" --goal "查找在售配件的本地商店" --rounds 2 --max-calls 30 --limit 2 --no-find-email
```

以上命令调用真实 API。追加 `--mock` 可离线检查端到端格式。只有实查才会规划、读网页与校验引文。CLI 使用本地服务时需在当前终端设置两个 URL，见搜索服务文档。


独立运行的 Python 信息检索模块。Business Research 查找有公开证据的 FPV 经销商，Content Research 查找近期视频和网页并生成视频创作参考。两条流程共用校验、检索、重试与导出。使用契约见 [INTERFACE.md](INTERFACE.md)，终端逐项操作见 [TUI_GUIDE.md](TUI_GUIDE.md)。

搜索工具如何接入、如何配置和查看实际调用过程，见 [搜索服务与模型调用](README_SEARCH_TOOLS.md)。

## Windows 快速体验

1. 解压后双击 `01_INSTALL.bat`。需要 Python 3.11 或更新版。
2. 双击 `03_START_TUI.bat` 或 `04_START_WEB.bat`。网页默认在 http://127.0.0.1:8501。选择 **Mock Mode** 可立即运行两类任务。
3. 准备实查时双击 `02_CONFIG.bat`，填入所需密钥，然后明确选择 **Live Mode**。连接测试也需主动执行。
4. 编辑 `INPUT/request.json` 后双击 `05_RUN_INPUT.bat`。按 M 用模拟，按 L 用真实 API。
5. `06_START_MCP.bat` 启动本地 stdio MCP，一般由客户端启动并持有标准输入输出。

打开网页后，可在左侧 **语言 / Language** 切换中英文。在经销商页面选国家下拉框，日本只是默认值。美国（US）、加拿大（CA）、德国（DE）、法国（FR）、西班牙（ES）、韩国（KR）、英国（GB）和意大利（IT）也有本地语言搜索模板。选择「其他国家或地区」可手输两位代码。

## 持续发现

勾选网页或 TUI 里的「只返回新发现」，或给 CLI 的 `business`、`content` 加 `--only-new`。JSON、Python 和 MCP 请求加入 `"only_new": true`。程序在同一输出目录参考已导出的结果。经销商按国家和行业归组，内容按主题归组。结果上限只管本次，后续运行可继续找。每次仍按原有请求预算运行，网页和经销商会轮换关键词，YouTube 续搜会兼顾新上传和按热度召回。没有新结果时会成功返回空批次，并在 `stats.discovery_outcome` 中标为 `no_new_results`。关闭该选项即可复查过去已发现的记录。

网页 **上下游对接** 或 TUI 主菜单 **6** 展示输入方式、结果位置和对接指南，完整字段见 [INTERFACE.md](INTERFACE.md)。

## macOS / Linux 或手动安装

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[web]'
x2-research config
x2-research menu
```

核心运行只需 `python -m pip install .`，也可直接安装 `dist/x2_research_engine-0.3.1-py3-none-any.whl`。按锁定版本安装，用 `python -m pip install -r requirements-lock.txt`，然后 `python -m pip install --no-deps .`。Windows PowerShell 可用 `py -3 -m venv .venv`、`& ".\.venv\Scripts\python.exe" -m pip install ".[web]"`，以及 `& ".\.venv\Scripts\x2-research.exe" menu`。

```sh
x2-research business --country JP --limit 10 --mock
x2-research content --topic "FPV drone" --platform youtube --days 30 --limit 10 --analyze-top 3 --mock
x2-research run INPUT/request.json --mock
python -m streamlit run app.py --server.address 127.0.0.1
x2-research doctor --json
```

离线演示的数据量有限。默认 10 条的请求可能以 `partial` 完成，这是有意展示部分成功。实查去掉 `--mock`，真实调用失败会报告失败或部分成功。

## 配置与成本

所有入口默认读写 `~/.x2-research/.env`。此文件是权限收紧的本地明文配置。可用 `X2_RESEARCH_CONFIG` 或 CLI 的 `--config` 切换配置文件。系统环境变量优先覆盖本地配置。当环境变量存在时，删除本地键不会移除系统环境变量。项目根目录的 `.env.example` 仅列出字段。

| 参数 | 用途 |
| --- | --- |
| `TAVILY_API_KEY` | 经销商、网页内容搜索和提取 |
| `GEMINI_API_KEY` | 结构化提取、相关性与视频理解。只配 YouTube 时可保留关键词匹配的部分结果 |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL` | 文本核验和结构化提取。配置密钥后优先调用 DeepSeek，默认 `deepseek-flash`；Gemini 继续用于直接视频理解 |
| `HUNTER_API_KEY` | 可选。补充公开通用业务邮箱并验证 |
| `YOUTUBE_API_KEY` | YouTube 搜索、详情和原始统计 |
| `EXA_API_KEY` | 可选。Exa 语义搜索 API 密钥 |
| `BRAVE_API_KEY` | 可选。Brave Search 网页检索 |
| `SEARXNG_URL` | 可选。SearXNG 实例的基础 URL（如 `http://localhost:8080`），需在实例配置中启用 JSON 搜索格式 |
| `VANE_URL` | 可选。Vane 实例的基础 URL（如 `http://localhost:3000`），需在 Vane 中设置聊天和嵌入模型 |
| `GEMINI_MODEL` / `GEMINI_VIDEO_MODEL` | 默认 `gemini-3.5-flash-lite`。可独立替换 |
| `OUTPUT_DIR` / `X2_VIDEO_TIMEOUT` | 可选。相对输出路径以配置文件目录为准。Gemini 单次视频分析请求默认超时 180 秒，重试时总耗时可能更长 |

`x2-research config status` 查看状态；`config set gemini` 隐藏输入；`config all` 批量配置；`config delete hunter` 删除本地值；`config models --text-model MODEL --video-model MODEL` 设置模型；`doctor --test all` 显式测试。连接测试会发请求，可能占用额度。

实查经销商及公开网页时，已配置的 Exa、SearXNG、Brave、Vane 会自动与 Tavily 一同搜索。Vane 使用实例返回的首个可用聊天和嵌入模型，将引用来源纳入候选。各服务结果交叉取样、去重，再进入 Tavily 正文提取和文本模型证据核验。查找公开网页需配置 Tavily 和 DeepSeek（或 Gemini）。`stats.search_hits`、`search_candidates` 和 `search_retained` 分别统计返回次数、唯一候选链接与最终收录贡献。同一个结果可能由多个服务发现。可选搜索服务失败会记录错误，其余服务继续运行。

每任务最多 25 条输出、75 个域名或网页候选、两页 YouTube 搜索、最多 25 个视频分析。网页界面默认分析 10 个视频，命令行和 API 默认分析 3 个。超过 20 分钟或无法读取的视频用可用的标题和简介展示。经销商优先使用官网公开的通用商务邮箱。视频的播放量、点赞量与评论量直接来自 YouTube，网页按核验的发布日期排列。未确认的 Shorts 仅标为候选。YouTube API 元数据导出标有刷新或删除日期，部署方及数据接收方应按 [YouTube 开发者政策](https://developers.google.com/youtube/terms/developer-policies) 于相应期限刷新或删除可缓存数据。服务无后台调度，输出快照的维护由使用方负责。

内容详情可从本轮结果、任务历史和累计记录打开。网页正文摘要和要点保存在 `content.json` 的 `description`，YouTube 的同名字段是发布者原始简介。可读取的 YouTube 视频会在 `briefs.json` 中记录叙事概述、画面和声音描述，以及按时间排列的分镜。

符合条件但未进入本轮正式结果的实查内容保存在 `content_queue.json`。在同一检索范围选「只返回新发现」时，会优先收录符合当前筛选条件的队列条目。网页也可以点「继续收录已核验结果」。

## 交付和接入

- 源码 checkout 和 BAT 默认写项目 `OUTPUT/{job_id}/`。纯 wheel 安装默认写用户目录 `~/.x2-research/OUTPUT`。可用 `--output-dir` 或 `X2_RESEARCH_HOME` 定位。
- Email Marketing 读 `dealers.json`。AI Video Generation 用 `job_id` 和 `content_id` 关联 `content.json`、`briefs.json`。将整个任务目录发给同事即可。
- [Paperclip 接入](integrations/paperclip/README.md) · [T3 Code 接入](integrations/t3code/README.md)。
- 本地 Streamlit 的 API 管理只在显式绑定回环地址时启用。远程部署用经过认证的管理通道配置密钥，默认隐藏网页密钥维护功能。MCP Streamable HTTP 只监听回环，公网接入需要在反代配置 HTTPS、鉴权、来源与限流。Dots 没有纳入直接集成。

## Streamlit Community Cloud

部署配置使用仓库根目录的 app.py、requirements.txt 和 Python 3.12。将源码推送到专用的私有 GitHub 仓库，在 [Community Cloud](https://share.streamlit.io/) 授权该仓库并部署，然后在应用设置确认访问方式为私有。模拟模式可以直接运行。

启用实查时，在 Community Cloud 应用设置的 Secrets 中添加所需服务的顶层键，如 TAVILY_API_KEY、GEMINI_API_KEY、HUNTER_API_KEY、YOUTUBE_API_KEY。Streamlit 会将顶层密钥作为环境变量提供给应用。先确认应用的访问方式为私有。网页和 TUI 的本机配置独立于云端。

若部署方已授权公开访客使用 API 额度，可在该应用的 Secrets 顶层另加 `X2_STREAMLIT_LIVE_ONLY = "1"`。应用只提供实查，每个浏览器会话查看、下载及去重使用自己的任务目录。访问者关闭会话后，应自行保留已下载文件。

实查部署用独立的 GitHub 数据仓库长期保存经销商和网页检索历史。在云端 Secrets 设置 `X2_DEALER_ARCHIVE_REPO` 和专用写入密钥 `X2_DEALER_ARCHIVE_SSH_KEY`。档案的访问权限跟随 Streamlit 应用，公开应用的访客都可以浏览累计记录和任务历史。YouTube 结果显示服务实例里最近 30 天的记录。

Streamlit 页底的「累计检索记录」可独立筛选经销商和内容。每行写明颜色、状态、未收录原因和固定记录 ID。经销商 ID 由国家与规范域名生成，内容 ID 由规范链接生成。

云端结果和持续检索历史写在运行实例的输出目录。请下载需要留存的结果。如果需要实例重建后接续检索历史，应为云端配置持久化存储。[部署说明](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [云端密钥设置](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

## Plan B · 搜索、视频与邮箱服务

下表是第二阶段的评估清单。当前 Demo 的服务和配置字段按上文使用。候选服务尚未做带密钥的联调。

| 当前环节 | 优先比较的备选 | 怎样用在 X2 |
| --- | --- | --- |
| Tavily 搜索与提取 | Exa Search + Contents；Brave Search API + Trafilatura；Firecrawl | 用 Exa 先对比网页召回和正文提取。Brave 可按语言、市场和时间筛选，Trafilatura 在本地从 HTML 提取正文。Firecrawl 可作为搜索和抓取一体的备选。[Exa Search](https://exa.ai/docs/reference/search) · [Exa Contents](https://exa.ai/docs/reference/get-contents) · [Brave](https://api-dashboard.search.brave.com/documentation/services/web-search) · [Trafilatura](https://trafilatura.readthedocs.io/en/latest/) · [Firecrawl](https://www.firecrawl.dev/search) |
| YouTube 搜索、热度与相似选题 | vidIQ 官方 MCP；人工参考 Viewstats、Google Trends 和 TikTok Creative Center | 用 vidIQ 找热门、超常表现和相似视频，再用原视频链接回查 YouTube Data API 的发布时间和播放量。分析时把工具自身的评分和平台原始统计分开。Google Trends 可查看搜索兴趣；TikTok Creative Center 可按区域找趋势素材。[vidIQ MCP](https://github.com/vid-io/vidiq-mcp) · [Viewstats](https://viewstats.zendesk.com/hc/en-us/articles/22966325342107-What-is-Viewstats) · [Google Trends](https://developers.google.com/search/docs/monitor-debug/trends-start) · [TikTok Creative Center](https://ads.tiktok.com/resources/help/article/how-to-use-trends) |
| Gemini 文本与视频理解 | OpenAI Structured Outputs 可备选文本提取；视频先保留 Gemini | 文本可沿用现有字段做对比。Gemini 支持公开 YouTube URL 作为视频输入。OpenAI 视频接口需要上传文件或提供可读取的视频文件，只对具备处理权限的素材做评估。视频读取失败时，可回到现有的仅元数据结果。[Gemini 视频](https://ai.google.dev/gemini-api/docs/video-understanding) · [OpenAI 结构化输出](https://developers.openai.com/api/docs/guides/structured-outputs) · [OpenAI 视频](https://developers.openai.com/api/docs/guides/tools-video-understanding) |
| Hunter 邮箱搜索与验证 | Snov.io；或沿用官网公开联系信息 | Snov.io 可做域名搜索和邮箱验证。继续优先收录有来源的公开通用商务邮箱，只有得到确认才标为已验证。[Snov.io API](https://snov.io/api) |

“Websites / Websits”可能指 **Exa Websets**。它是 Exa 的名单产品，支持按条件筛选、补充字段和监控新增匹配。适合定期发现经销商。导入结果时仍应核验官网证据，并按已有历史去重。“VID LQ”可能指 **vidIQ**，官方 MCP 同时覆盖趋势、超常表现、相似视频和选题。“VIRO”尚未确认；目前找到的 **ViroTok** 有 TikTok 趋势页面，公开资料里暂未确认可用于自动研究的 API，先作为人工参考。[Exa Websets](https://exa.ai/products/websets) · [vidIQ MCP](https://support.vidiq.com/en/articles/15082430-vidiq-mcp) · [ViroTok 趋势](https://virotok.com/trends/)

1. 先让 Tavily 和 Exa 在相同任务预算下分别跑日本、美国的经销商样本，使用本地语言和英文查询。至少跑两轮，比较新增且有官网证据的唯一域名数、正文提取成功率和每条合格结果成本。现有导出与去重规则继续用于评分。
2. 用同一组主题比较 YouTube 的近期及热门召回和 vidIQ 的趋势及相似视频建议。记录有原始链接、可核验且能转成原创选题的结果比例，再决定是否将 vidIQ 作为上游输入接入。
3. 根据前两步的实测决定是否增加供应商配置。先用模拟接口验证配额不足、请求超时、空结果和跨供应商去重，再用单独的测试密钥做小规模联调。

## 开发

```sh
python -m pip install -e '.[dev,web]'
python examples/generate_contracts.py
python -m pytest
python -m build
python examples/build_distribution.py
```

官方接口参考：[Tavily](https://docs.tavily.com/) · [Gemini 结构化输出](https://ai.google.dev/gemini-api/docs/structured-output) · [Gemini 视频](https://ai.google.dev/gemini-api/docs/video-understanding) · [Hunter](https://hunter.io/api-documentation) · [YouTube](https://developers.google.com/youtube/v3/docs) · [MCP SDK](https://github.com/modelcontextprotocol/python-sdk)。
