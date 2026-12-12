# Paperclip

1. 在运行 Agent 的环境安装 X2 Research Engine，并给实际服务用户配置密钥。可先用 Mock 做探针。
2. 本机 Codex 可使用 [Codex stdio 示例](../t3code/codex-mcp.toml)。在实际 Agent 的 Codex home 注册。托管运行时可能使用独立的 Codex home，因此优先按该运行时支持的方式设置。
3. 如使用 Paperclip Custom MCP Server Connector，先运行 `x2-research-mcp --transport streamable-http`。本机 MCP 客户端可使用 http://127.0.0.1:8765/mcp。如果 Paperclip 连接器拒绝回环地址，使用经过身份验证的 HTTPS 反向代理或改用下述 CLI。配置 HTTPS、认证、来源限制，按 Paperclip 支持的认证方式填写连接；避免公开无认证的 MCP。接入后只给指定 Agent 授予需要的三个工具。
4. 给 Research Agent 一条任务：调用 `find_distributors`，传 `{"request":{"country":"JP","limit":2},"mock":true}`，回传 `job_id` 和来源。实查时显式去掉 mock。

**Windows 本地 CLI 备用方式**。让已授权的 Agent 在 PowerShell 执行：

```powershell
& 'D:\Coding\X2 Research Engine\.venv\Scripts\python.exe' -m x2_research.cli business --country JP --limit 2 --mock --json
```

`manifest.files` 是任务目录内的索引。下游 Agent 同机可读文件，跨机器可接收序列化返回数据或由任务方共享输出目录。退出码 2 有可用记录。

[Paperclip Agent MCP 指南](https://docs.paperclip.ing/how-to/add-mcp-server-to-agent/) · [Custom MCP Connector](https://docs.paperclip.ing/connectors/custom-mcp-servers/)。
