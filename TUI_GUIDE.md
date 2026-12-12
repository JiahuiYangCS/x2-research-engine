# X2 Research Engine · 终端操作指南

在 Windows 双击 `03_START_TUI.bat`。也可以在已安装的环境运行 `x2-research menu`。输入菜单数字后按回车。提示里的方括号是默认值，直接回车即可。一般输入提示可用 `:back` 返回，配置密钥时用 `Ctrl+C` 返回上一级。终端菜单目前使用英文，点击网页左侧的 **语言 / Language** 可以切换 Streamlit 中英文。

## 主菜单

| 数字 | 英文界面 | 用途 |
| --- | --- | --- |
| 1 | Business Research | 找目标国家或地区的 FPV 经销商 |
| 2 | Content Research | 找近期 YouTube 或公开网页内容 |
| 3 | API Key Configuration | 添加、修改、删除和测试 API Key |
| 4 | Results and Exports | 列出最近的任务，按编号打开输出目录 |
| 5 | System Check | 显示生效的密钥配置状态、输出目录、模型和超时 |
| 6 | Upstream / Downstream Integrations | 查看标准输入、结果文件和对接文档路径 |
| 7 | User Guide | 查看本指南的本机路径和常用操作 |
| 0 | Exit | 退出 |

## 1 · 经销商检索

1. 在主菜单输入 `1`。在 **Mock Mode** 按回车用离线模拟。如果要真实检索，输入 `n`。
2. 在 **Only return new discoveries** 按回车开启持续发现。输入 `n` 可做一次普通检索，包括可能以前已见的结果。
3. **Country code** 默认 `JP`。输入 `US` 美国、`CA` 加拿大、`DE` 德国、`FR` 法国、`ES` 西班牙、`KR` 韩国、`GB` 英国、`IT` 意大利。菜单会显示这张列表。其他市场可输入两位国家代码，如 `AU`，用英文搜索模板。
4. **Industry** 默认 `FPV drone`。**Business type** 输入 `all` 搜全部，也可指定 `dealer`、`distributor`、`agent`、`wholesaler` 或 `retailer`。
5. **Limit** 是本次上限，范围 1–25。例如输入 `2`，用于快速测试。按需选择查找和验证商务邮箱，再填写可选说明。
6. 查看摘要。在 **Run in … Mode?** 输入 `y` 确认。完成后，在 **Open output directory?** 输入 `y` 打开结果目录。

## 2 · 内容检索

1. 在主菜单输入 `2`，选择模拟或实查，选择是否只返回新发现。
2. **Topic** 输入主题，默认 `FPV drone`。**Platform** 输入 `youtube`、`web` 或 `all`。查文章或讨论帖时选 `web` 或 `all`。
3. **Days** 选 7、30 或 90 天。**Content type** 可选 `all`、`long_video`、`short_video`、`article` 或 `discussion`。
4. **Limit** 是本次返回上限。**Videos to analyze** 是其中最多分析几个视频，范围 0–5。想先快速看搜索结果，可以设为 `0`。
5. 回车完成可选说明，输入 `y` 确认。运行完可打开结果目录。

## 3 · 密钥填在哪里

真实密钥默认保存到当前 Windows 用户的 `%USERPROFILE%\.x2-research\.env`。不必自己建文件，也不用把密钥填进项目的 `.env.example`。如果通过 `--config` 或 `X2_RESEARCH_CONFIG` 指定了其他文件，按界面显示的实际路径为准。Streamlit 和 TUI 默认共用配置，系统环境变量优先。

主菜单 **3** 进去后：

| 数字 | 动作 |
| --- | --- |
| 1 | 看各服务是否已配置，界面只显示状态 |
| 2 | 新增或替换单项，服务名可填 `tavily`、`gemini`、`hunter` 或 `youtube`，粘贴的密钥不会回显 |
| 3 | 删除选定服务的本地密钥，系统环境变量需要在系统里单独移除 |
| 4 | 依次配置所有服务，留空保留原值 |
| 5 | 显式测试一项或全部已配置服务，可能使用额度 |
| 6 | 修改 Gemini 文本模型和视频模型 |
| 0 | 返回主菜单 |

`X2_VIDEO_TIMEOUT=180` 中的 180 是 **Gemini 单次视频分析请求的超时秒数**，也就是三分钟。启用重试时总等待时间可能更长。它与视频时长、搜索范围、运行频率、每次结果数分别独立。可选范围为 30–600 秒。

## 反复搜时会怎样

保持同一个输出目录。同一市场和行业，或同一内容主题，开启「只返回新发现」后，会以已写入该目录的任务结果为历史，从新候选中继续找。企业按域名和规范化名称去重，内容按链接去重。企业与网页会换搜索角度，YouTube 续搜会在请求范围内兼顾近期上传和热门视频。YouTube 实查只使用最近 30 天的导出作为去重参考。

每次可以只取少量。搜到两条就交付两条，搜不到新的会明确提示本轮完成且没有新发现。模拟目录和真实目录里的记录由 `is_mock` 区分，彼此不参与去重。模拟库数量有限。想复查已知企业或刷新视频资料，可以关闭「只返回新发现」。

## 6 · 上下游对接

- **上游输入**。编辑 [INPUT/request.json](INPUT/request.json)，或者参照 [业务模板](INPUT/business_template.json) 和 [内容模板](INPUT/content_template.json)。脚本或 Agent 可以调用 `x2-research run INPUT/request.json --json`、Python `run_research` 或同名 MCP 工具。测试时显式用 `--mock`。
- **下游结果**。主菜单 **4** 打开任务目录，或者在网页「结果与导出」下载。先读 `manifest.json` 找相对文件名。邮件模块读 `dealers.json`，视频模块读同一任务的 `content.json` 和 `briefs.json`。输出快照可以直接交给同事。
- 字段定义、示例、成功和失败判断见 [INTERFACE.md](INTERFACE.md)。接入已有 Agent 平台见 [Paperclip](integrations/paperclip/README.md) 与 [T3 Code](integrations/t3code/README.md)。
