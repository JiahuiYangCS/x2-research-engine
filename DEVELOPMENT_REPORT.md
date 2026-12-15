# X2 Research Engine 开发报告

交付日期为 2026-12-11，版本为 0.1.0。项目位于 `D:\Coding\X2 Research Engine`。

## 0.2.0 更新

Streamlit 增加中英文切换、九个带本地语言搜索模板的国家预设和手动代码。新增可选持续发现模式、每轮上限说明以及上下游对接入口。另附 TUI_GUIDE.md，解释终端菜单、API Key 配置和 Gemini 视频超时。Windows 下 42 项 pytest 测试通过。用模拟接口验证了企业搜索词轮换、YouTube 近期上传与热门搜索、已有结果去重、同范围并发和空批次。Streamlit 使用当前版本重新启动并通过本地健康检查。

## 已实现

- 独立 Python 包和统一 `run_research`，包含 Business Research 和 Content Research。
- 六种入口共用处理逻辑，包括 Streamlit、TUI、JSON、CLI、Python 和 MCP。
- 统一密钥管理、按服务配置检查、受限 HTTP 重试、来源与 ID、JSON/CSV 清单、Pydantic Schema。
- Paperclip 和 T3 Code 的可选接入，及两个下游的样例和读取脚本。
- 打包目标包括 wheel、sdist、锁文件和 X2-Research-Engine.zip。

## 验证

使用 Windows PowerShell 和 Python 3.12.14。离线验收使用 pytest、respx、Streamlit AppTest 和 MCP SDK 客户端，35 项 pytest 测试通过。其中 HTTP/stdio MCP 经过本机协议调用。验证范围包括两条流程、限重试、错误和降级、CLI JSON/退出码、TUI、Streamlit、密钥维护、契约和输出。Streamlit 本机健康检查返回 200。已在带中文和空格的 ZIP 解压路径验收 Windows 安装与菜单脚本，修正了重定向终端使用旧代码页时的 pip 输出问题。Python 3.11 是声明的最低版本，依赖锁按 3.11 及以上生成，本次实测为 3.12。已运行 python -m build，源码目录外的干净环境安装 wheel 后，两条 CLI Mock 各返回 2 条有效记录。确认 wheel 包含查询模板、sdist 包含 INPUT，ZIP 清单未包含私有数据、虚拟环境、真实配置或 ZIP 自身。JSON Schema 与示例以及两个下游读取脚本均已验证。

当前未配置 Tavily、Gemini、Hunter 或 YouTube 的真实密钥。Live 入口实际运行后报告缺配置，未替换成模拟结果。日本经销商、近期热门视频、Gemini 的实际多模态权限、Paperclip 连接器与 T3 Code 界面联调需在有对应凭据、模型权限和运行配置时验证。Paperclip 与 T3 Code 的本地安装无需改动即可参考接入文档。

## 2026-12-14 无密钥复测

在子进程移除 Tavily、Gemini、YouTube 和 Hunter 的四个环境变量，另指定一个全新的空配置路径运行专项验收。两条流程各连续检索两次，每轮返回 2 条结果，开启“只返回新发现”后批次之间无重复。对应的 Live 任务分别返回缺少 Tavily/Gemini 和 YouTube 的明确错误。专项验收记录 HTTP 出站调用为 0。回归套件共 42 项测试通过；真实 API 的权限、额度和结果质量留待取得密钥后验证。备用供应商调研和下一阶段验收条件见 [README](README.md)。
