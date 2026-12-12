# X2 Research Engine

独立运行的 Python 信息检索模块。Business Research 查找有公开证据的 FPV 经销商，Content Research 查找近期视频和网页并生成视频创作参考。两条流程共用校验、检索、重试与导出。使用契约见 [INTERFACE.md](INTERFACE.md)，终端逐项操作见 [TUI_GUIDE.md](TUI_GUIDE.md)。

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

核心运行只需 `python -m pip install .`，也可直接安装 `dist/x2_research_engine-0.2.0-py3-none-any.whl`。按锁定版本安装，用 `python -m pip install -r requirements-lock.txt`，然后 `python -m pip install --no-deps .`。Windows PowerShell 可用 `py -3 -m venv .venv`、`& ".\.venv\Scripts\python.exe" -m pip install ".[web]"`，以及 `& ".\.venv\Scripts\x2-research.exe" menu`。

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
| `HUNTER_API_KEY` | 可选。补充公开通用业务邮箱并验证 |
| `YOUTUBE_API_KEY` | YouTube 搜索、详情和原始统计 |
| `GEMINI_MODEL` / `GEMINI_VIDEO_MODEL` | 默认 `gemini-3.8-flash`。可独立替换 |
| `OUTPUT_DIR` / `X2_VIDEO_TIMEOUT` | 可选。相对输出路径以配置文件目录为准。Gemini 单次视频分析请求默认超时 180 秒，重试时总耗时可能更长 |

`x2-research config status` 查看状态；`config set gemini` 隐藏输入；`config all` 批量配置；`config delete hunter` 删除本地值；`config models --text-model MODEL --video-model MODEL` 设置模型；`doctor --test all` 显式测试。连接测试会发请求，可能占用额度。

每任务最多 25 条输出、75 个域名或网页候选、两页 YouTube 搜索、最多 5 个视频分析。默认分析 3 个，视频超过 20 分钟或不可用时降级。经销商优先使用官网公开的通用商务邮箱。视频的播放量、点赞量与评论量直接来自 YouTube，网页按核验的发布日期排列。未确认的 Shorts 仅标为候选。YouTube API 元数据导出标有刷新或删除日期，部署方及数据接收方应按 [YouTube 开发者政策](https://developers.google.com/youtube/terms/developer-policies) 于相应期限刷新或删除可缓存数据。服务无后台调度，输出快照的维护由使用方负责。

## 交付和接入

- 源码 checkout 和 BAT 默认写项目 `OUTPUT/{job_id}/`。纯 wheel 安装默认写用户目录 `~/.x2-research/OUTPUT`。可用 `--output-dir` 或 `X2_RESEARCH_HOME` 定位。
- Email Marketing 读 `dealers.json`。AI Video Generation 用 `job_id` 和 `content_id` 关联 `content.json`、`briefs.json`。将整个任务目录发给同事即可。
- [Paperclip 接入](integrations/paperclip/README.md) · [T3 Code 接入](integrations/t3code/README.md)。
- 本地 Streamlit 的 API 管理只在显式绑定回环地址时启用。远程部署用经过认证的管理通道配置密钥，默认隐藏网页密钥维护功能。MCP Streamable HTTP 只监听回环，公网接入需要在反代配置 HTTPS、鉴权、来源与限流。Dots 没有纳入直接集成。

## Streamlit Community Cloud

部署配置使用仓库根目录的 app.py、requirements.txt 和 Python 3.12。将源码推送到专用的私有 GitHub 仓库，在 [Community Cloud](https://share.streamlit.io/) 授权该仓库并部署，然后在应用设置确认访问方式为私有。模拟模式可以直接运行。

启用实查时，在 Community Cloud 应用设置的 Secrets 中添加所需服务的顶层键，如 TAVILY_API_KEY、GEMINI_API_KEY、HUNTER_API_KEY、YOUTUBE_API_KEY。Streamlit 会将顶层密钥作为环境变量提供给应用。先确认应用的访问方式为私有。网页和 TUI 的本机配置独立于云端。

云端结果和持续检索历史写在运行实例的输出目录。请下载需要留存的结果。如果需要实例重建后接续检索历史，应为云端配置持久化存储。[部署说明](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [云端密钥设置](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

## 开发

```sh
python -m pip install -e '.[dev,web]'
python examples/generate_contracts.py
python -m pytest
python -m build
python examples/build_distribution.py
```

官方接口参考：[Tavily](https://docs.tavily.com/) · [Gemini 结构化输出](https://ai.google.dev/gemini-api/docs/structured-output) · [Gemini 视频](https://ai.google.dev/gemini-api/docs/video-understanding) · [Hunter](https://hunter.io/api-documentation) · [YouTube](https://developers.google.com/youtube/v3/docs) · [MCP SDK](https://github.com/modelcontextprotocol/python-sdk)。
