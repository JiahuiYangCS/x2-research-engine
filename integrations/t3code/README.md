# T3 Code

在运行 T3 Code Agent 的机器安装包和配置密钥。T3 Code 选 Codex 时，可用 Codex 自己的 MCP 设置注册本项目。在 Windows PowerShell 里运行：

```powershell
codex mcp add x2-research -- 'D:\Coding\X2 Research Engine\.venv\Scripts\python.exe' -m x2_research.mcp_server
codex mcp list
```

或参考 [codex-mcp.toml](codex-mcp.toml) 加到 Codex 的用户配置。注册后在 T3 Code 里执行 Restart agent session，然后让它调用 `find_distributors`，参数为 `{"request":{"country":"JP","limit":2},"mock":true}`。Agent 也可以调用同机的 `x2-research business --country JP --limit 2 --mock --json`。远程运行时要在实际运行 Codex 的主机安装并配置，路径也以该主机为准。

[官方说明](https://t3.codes/docs/tools)。
