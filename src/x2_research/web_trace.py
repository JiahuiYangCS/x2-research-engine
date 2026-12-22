from collections import Counter

import streamlit as st
from pydantic import TypeAdapter

from .results import artifact, read_items
from .schemas import ResearchTraceEntry

PROVIDER_LABELS = {"tavily": "Tavily", "gemini": "Google Gemini", "deepseek": "DeepSeek", "youtube": "YouTube Data API", "hunter": "Hunter",
                   "exa": "Exa", "searxng": "SearXNG", "vane": "Vane", "brave": "Brave", "openai": "OpenAI API"}
OPERATIONS = {
    "request": ("API request", "API 请求"),
    "openai_search": ("GPT 6.3 web sources · POST /responses", "GPT 6.3 联网补搜 · POST /responses"),
    "tavily_search": ("Search websites · POST /search", "搜索网站 · POST /search"),
    "tavily_extract": ("Read webpage text · POST /extract", "提取网页正文 · POST /extract"),
    "exa_contents": ("Read pages · POST /contents", "读取正文 · POST /contents"),
    "exa_search": ("Semantic web search · POST /search", "语义网页搜索 · POST /search"),
    "searxng_search": ("Aggregated web search · GET /search", "聚合网页搜索 · GET /search"),
    "brave_search": ("Web search · GET /res/v1/web/search", "网页搜索 · GET /res/v1/web/search"),
    "vane_models": ("Read available models · GET /api/providers", "读取可用模型 · GET /api/providers"),
    "vane_search": ("AI search and citations · POST /api/search", "AI 检索与引用 · POST /api/search"),
    "youtube_search": ("Search videos · GET /youtube/v3/search", "搜索视频 · GET /youtube/v3/search"),
    "youtube_details": ("Read video details · GET /youtube/v3/videos", "读取视频详情和统计 · GET /youtube/v3/videos"),
    "gemini_text": ("Check text or evidence · POST /interactions", "筛选文本相关性或核验证据 · POST /interactions"),
    "gemini_video": ("Analyze video · POST /interactions", "分析视频画面 · POST /interactions"),
    "gemini_model": ("Check model availability", "检查模型可用性"),
    "deepseek_text": ("Structured text analysis · POST /chat/completions", "结构化文本核验 · POST /chat/completions"),
    "hunter_lookup": ("Find public business email · GET /v2/domain-search", "按域名查找公开商务邮箱 · GET /v2/domain-search"),
    "hunter_verify": ("Verify business email · GET /v2/email-verifier", "验证商务邮箱 · GET /v2/email-verifier"),
    "hunter_account": ("Check Hunter connection", "检查 Hunter 连接"),
}
STATUSES = {
    "step": ("Entered stage", "已进入"),
    "running": ("Awaiting response", "等待响应"),
    "success": ("HTTP success", "请求成功"),
    "failed": ("Request failed", "请求失败"),
    "retry": ("Failed; retry scheduled", "失败，等待重试"),
    "interrupted": ("Interrupted", "已中断"),
}
TRACE_ENTRIES = TypeAdapter(list[ResearchTraceEntry])


def show_usage(stats, tr):
    """Display each service's own units, without extrapolating a combined bill."""
    if "http_calls" not in stats:
        return
    calls = stats["http_calls"]
    parts = [tr(f"{calls} requests incl. retries", f"{calls} 次请求（含重试）")]
    if "elapsed_ms" in stats:
        parts.append(f"{stats['elapsed_ms']/1000:.1f} s")
    if (n := stats.get("max_parallel", 0)) > 1:
        parts.append(tr(f"Up to {n} parallel sources", f"最多 {n} 路并行"))
    st.write(" · ".join(parts))
    if "search_urls" in stats:
        urls, read = stats["search_urls"], stats.get("read_urls", 0)
        parts = [tr(f"{urls} distinct URLs", f"去重后 {urls} 个网址"),
                 tr(f"{read} pages read", f"读到 {read} 页正文")]
        if "cited_domains" in stats:
            sites = stats["cited_domains"]
            parts.append(tr(f"{sites} sites cited", f"引用 {sites} 个网站"))
        st.caption(" · ".join(parts))
    mode = stats.get("search_mode")
    if mode:
        names = {"economy": tr("Save", "经济"), "balanced": tr("Auto", "均衡"), "expanded": tr("Max", "增强")}
        st.caption(tr("Search mode · ", "搜索方式 · ") + names.get(mode, mode))
    if stats.get("source_ms"):
        hits, extra = stats.get("search_hits", {}), stats.get("exclusive_urls", {})
        st.dataframe([{tr("Index", "检索渠道"): PROVIDER_LABELS.get(key, key),
                       tr("Hits", "返回链接"): hits.get(key, 0),
                       tr("Unique to index", "独有网址"): extra.get(key, 0),
                       tr("Failed lookups", "失败次数"): stats.get("source_failures", {}).get(key, 0),
                       tr("Time (s)", "累计用时（秒）"): round(ms/1000, 2)}
                      for key, ms in stats["source_ms"].items()], hide_index=True, width="stretch")
        st.caption(tr("An exclusive URL appeared on only one index. Parallel times overlap.",
                      "独有网址只被一个渠道找到。各渠道并行运行，耗时不能直接相加。"))
    usage = stats.get("reported_usage", {})
    labels = {"tavily_credits": "Tavily credits", "exa_micro_usd": "Exa USD",
              "openai_web_calls": tr("GPT search events", "GPT 搜索事件"),
              "openai_input_tokens": tr("OpenAI input tokens", "OpenAI 输入 token"),
              "openai_output_tokens": tr("OpenAI output tokens", "OpenAI 输出 token"),
              "deepseek_input_tokens": tr("DeepSeek input tokens", "DeepSeek 输入 token"),
              "deepseek_output_tokens": tr("DeepSeek output tokens", "DeepSeek 输出 token")}
    items = []
    for key, label in labels.items():
        if key in usage:
            amount = usage[key]
            value = f"{amount/1_000_000:.6f}".rstrip("0").rstrip(".") if key == "exa_micro_usd" else f"{amount:,}"
            items.append(f"{label} {value}")
    if items:
        st.caption(" · ".join(items))
        st.caption(tr("Only reported usage is shown. Billing may differ.", "仅汇总服务商返回的用量，费用以账单为准。"))


def show_workflow(task_type, tr, *, mock=None, text_provider=None):
    st.subheader(tr("Research flow and tool calls", "程序步骤与 API 调用"))
    model_name = PROVIDER_LABELS.get(text_provider, tr("Text model", "文本模型"))
    setup = (tr("Inputs and history", "条件与历史"), tr(
        "Python and Pydantic validate inputs and read previous results for deduplication.",
        "Python 和 Pydantic 校验输入，并读取历史结果用于去重。",
    ))
    export = (tr("Results and exports", "整理与导出"), tr(
        "Python applies the result limit and writes CSV and JSON.",
        "Python 应用返回上限，再保存 CSV 和 JSON。",
    ))
    if task_type == "business":
        stages = (
            setup,
            ("Tavily / Exa / SearXNG / Vane / Brave", tr("Rank distinct candidate sites and read pages with Tavily or Exa.", "多路查找候选官网并去重排序，再由 Tavily 或 Exa 提取公开网页正文。")),
            (model_name, tr("Check local operations and sales evidence in batches.", "分批核验本地经营和销售证据。")),
            ("Hunter", tr("Look up or verify generic business email for eligible companies as needed.",
                          "按需为通过核验的企业查找或验证通用商务邮箱。")),
            export,
        )
        st.caption(tr("Email checks may run between model batches.", "每批模型核验后可以按需查邮箱，再继续核验下一批。"))
    else:
        stages = (
            setup,
            ("YouTube Data API / Tavily / Exa / SearXNG / Vane / Brave", tr("Retrieve video metadata and search public web pages through configured services.",
                                           "按选择查 YouTube 视频、通过已配置的服务搜索公开网页，或两者。")),
            (model_name, tr("Check relevance and, for web pages, publication evidence.",
                          "筛选主题相关性，并核验网页的发布日期证据。")),
            (tr("Optional video analysis", "可选视频分析"), tr("Gemini analyzes selected public videos if requested.",
                                                          "只有需要时，Gemini 才分析选中的公开视频。")),
            export,
        )
    for index, (column, (title, details)) in enumerate(zip(st.columns(len(stages)), stages), 1):
        with column:
            st.markdown(f"**{index}. {title}**")
            st.caption(details)
    st.caption(tr(
        "Packages · Streamlit displays the UI, Pydantic validates data, HTTPX sends requests to DeepSeek and search tools, "
        "and google-genai handles Gemini calls. Python json and csv write exports.",
        "工具包 · Streamlit 显示界面，Pydantic 校验数据，HTTPX 调用 DeepSeek 和搜索服务，Gemini 通过 google-genai SDK 调用，Python json 和 csv 负责导出。",
    ))
    if mock:
        st.info(tr("This run uses local demo data and makes no external API calls.",
                   "本次使用本地演示数据，第三方 API 调用次数为 0。"))


def timeline_widgets(tr):
    summary, latest = st.empty(), st.empty()
    st.caption(tr("Live terminal · scroll up to review earlier steps", "实时终端 · 向上滚动查看早期步骤"))
    with st.container(height=420, border=True, autoscroll=True, key="research-terminal"):
        terminal = st.empty()
    with st.expander(tr("Full structured call history", "完整 API 调用明细")):
        detail = st.empty()
    return summary, latest, terminal, detail


def show_timeline(entries, tr, format_step, widgets=None):
    summary, latest_view, terminal, detail = widgets or timeline_widgets(tr)
    if not entries:
        terminal.text(tr("Waiting for research steps. Detailed history is available for new runs.",
                         "等待检索步骤。运行新版任务后，这里会显示实际步骤和 API 调用记录。"))
        return
    counts = Counter(entry.provider for entry in entries if entry.provider)
    counts_text = " · ".join(f"{label} {counts[name]}" for name, label in PROVIDER_LABELS.items())
    summary.caption(tr(f"Actual HTTP attempts · {counts_text}", f"各服务实际请求次数（含重试）· {counts_text}"))
    latest = entries[-1]
    current = format_step(latest.action) if latest.provider is None else tr(
        *OPERATIONS.get(latest.action, OPERATIONS["request"]))
    current = current[:300] + ("…" if len(current) > 300 else "")
    status = tr(*STATUSES[latest.status])
    name = PROVIDER_LABELS.get(latest.provider, latest.provider) if latest.provider else "Python"
    context = next((format_step(entry.action) for entry in reversed(entries) if entry.provider is None), "")
    context = context[:300] + ("…" if len(context) > 300 else "")
    latest_view.text(tr(f"Current operation · {name} · {current} · {status}",
                        f"当前操作 · {name} · {current} · {status}") + (f"\n{context}" if latest.provider and context else ""))
    headers = (tr("Order", "序号"), tr("Start", "开始时间"), tr("Tool", "工具"), tr("Operation", "操作"),
               tr("Status", "状态"), "HTTP", tr("Duration", "耗时"))
    rows = []
    lines = []
    for entry in entries:
        tool = PROVIDER_LABELS.get(entry.provider, entry.provider) if entry.provider else "Python"
        action = (tr(*OPERATIONS.get(entry.action, OPERATIONS["request"])) if entry.provider
                  else format_step(entry.action))
        finish = entry.finished_seconds
        duration = f"{finish - entry.started_seconds:.1f}s" if finish is not None else "—"
        rows.append(dict(zip(headers, (
            entry.sequence, f"+{entry.started_seconds:.1f}s", tool, action,
            tr(*STATUSES[entry.status]), str(entry.http_status or "—"), duration,
        ))))
        lines.append(f"{entry.sequence:03d}  +{entry.started_seconds:6.1f}s  [{tool}]  {action}  |  "
                     f"{tr(*STATUSES[entry.status])}  HTTP {entry.http_status or '—'}  {duration}")
    terminal.text("\n".join(lines))
    detail.dataframe(rows, hide_index=True, height=min(355, 40 + 34 * len(rows)), column_config={
        headers[3]: st.column_config.TextColumn(headers[3], width="large"),
    })


def read_trace(directory, manifest):
    if file := manifest.files.get("research_trace.json"):
        try:
            return TRACE_ENTRIES.validate_python(read_items(artifact(directory, file)))
        except (OSError, ValueError, KeyError):
            return []
    return []
