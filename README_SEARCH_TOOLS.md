# Research Engine C · 搜索服务和本地部署

## 选用哪种服务

| 模块 | 选择与约束 |
| --- | --- |
| [Tavily](https://docs.tavily.com/documentation/api-reference/endpoint/extract) | 搜索和批量提取原文。经销商和内容网页实查需要 TAVILY_API_KEY。通用问答也可仅用 Exa 搜索并读取正文。 |
| [Exa Search](https://exa.ai/docs/reference/search) | EXA_API_KEY 调用 /search，扩大语义召回。通用问答通过 /contents 补读正文。旧代码用的是这个接口。[Websets](https://exa.ai/docs/websets/quickstart) 是可独立评测的名单任务产品。 |
| [SearXNG](https://docs.searxng.org/dev/search_api.html) | SEARXNG_URL 指向启用 JSON 的实例，覆盖多引擎搜索。上游可能限流，不能保证每个引擎都有结果。 |
| [Vane](https://github.com/ItzCrazyKns/Vane/blob/master/docs/API/SEARCH.md) | VANE_URL 指向已配置模型的实例。取 /api/providers 和 /api/search 引用，重新读原文。C 智能体每轮只给首条查询调用 Vane，避免为相似词重复生成答案。 |
| [Brave](https://api-dashboard.search.brave.com/documentation/services/web-search) | BRAVE_API_KEY 可选。独立索引补充长尾官网。适配器已离线测试，本机未配置密钥。 |
| [Firecrawl](https://docs.firecrawl.dev/features/search) | 待评测。优先用 Tavily 失败的页面比较正文可读率和每页成本。 |
| [Parallel](https://docs.parallel.ai/search/search-quickstart) | 待评测。按相同调研目标比较搜索摘录覆盖和每个新增合格域名的成本。 |
| [OpenAI Web Search](https://developers.openai.com/api/docs/guides/tools-web-search) | 可作为独立对照组记录来源、搜索时间和合格率。未连接该接口。 |

文本规划和核验优先使用 DeepSeek，未配置时选 Gemini。视频分析走 Gemini。Vane 本地部署使用 DeepSeek 和 Transformers，并把搜索请求交给 SearXNG。不同工具找到同一网页只是一条证据。服务在本机运行时，搜索词和网页内容仍会发给相应外部服务。

## Windows 原生部署

本机已完成部署，重启后双击 07_START_AGENT_C.bat。仅绑定回环地址。已有网页在运行时直接打开 http://127.0.0.1:8503 。新电脑先安装 Git、uv 和 Python 3.11+，执行 01_INSTALL.bat 和 02_CONFIG.bat，配好 Tavily、DeepSeek，再从项目根目录运行以下 PowerShell 命令。

```powershell
.\.venv\Scripts\python.exe integrations/search-services/install_windows.py
.\.venv\Scripts\python.exe integrations/search-services/local.py --configure
.\07_START_AGENT_C.bat
```

安装脚本将固定版本的 SearXNG、Python 3.13、Vane、Node 22 与依赖放在用户目录的 .x2-research/services。为 Windows 兼容，调整了 SearXNG 的 POSIX pwd 导入。本部署不使用 Valkey。Vane 的配置存放在 runtime/data/config.json，--configure 会把本地 DeepSeek 密钥写入受限文件。换密钥后停止本实例再执行 --configure。不要上传整个服务目录。安装脚本用于首次安装，重新执行会恢复上游源码。服务日志在该目录的 *.log.runtime，请勿对外分享。关闭网页不会关闭本地服务。需要停止时通过任务管理器核对监听 8888、3000 和 8503 的进程及路径后再结束。

07 脚本只为启动的应用进程设置地址。CLI、Python、MCP 可在启动前设置以下环境变量，或通过 02 写入用户共享配置。云端无法直接访问本机回环接口。

```powershell
$env:SEARXNG_URL='http://127.0.0.1:8888'
$env:VANE_URL='http://127.0.0.1:3000'
.\.venv\Scripts\x2-research.exe doctor --test searxng
.\.venv\Scripts\x2-research.exe doctor --test vane
```

健康检查访问 SearXNG /healthz 和 Vane /api/providers。doctor 会运行真实搜索，可能计费。搜索失败先查工具调用日志及配额。Vane 内部模型调用独立计费。

## Docker 备选

已有 Docker 的主机可在 integrations/search-services 目录生成随机 SEARXNG_SECRET 环境变量并执行 docker compose up -d。Vane 初次使用时配置聊天和嵌入模型，SearXNG 地址可填 http://searxng:8080 。与原生模式共用端口，请任选一种。Compose 使用上游 latest 镜像，本次仅验证 Windows 原生路径。
