from collections import Counter

import streamlit as st
from pydantic import TypeAdapter

from .results import artifact, read_items
from .schemas import ResearchTraceEntry

PROVIDER_LABELS = {"tavily": "Tavily", "gemini": "Google Gemini", "youtube": "YouTube Data API", "hunter": "Hunter"}
OPERATIONS = {
    "request": ("API request", "API 请求"),
    "tavily_search": ("Search websites · POST /search", "搜索网站 · POST /search"),
    "tavily_extract": ("Read webpage text · POST /extract", "提取网页正文 · POST /extract"),
    "youtube_search": ("Search videos · GET /youtube/v3/search", "搜索视频 · GET /youtube/v3/search"),
    "youtube_details": ("Read video details · GET /youtube/v3/videos", "读取视频详情和统计 · GET /youtube/v3/videos"),
    "gemini_text": ("Check text or evidence · POST /interactions", "筛选文本相关性或核验证据 · POST /interactions"),
    "gemini_video": ("Analyze video · POST /interactions", "分析视频画面 · POST /interactions"),
    "gemini_model": ("Check model availability", "检查模型可用性"),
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


def show_workflow(task_type, tr, *, mock=None):
    st.subheader(tr("Research flow and tool calls", "程序步骤与 API 调用"))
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
            ("Tavily", tr("Find candidate sites, then extract their public pages.", "先找候选官网，再提取公开网页正文。")),
            ("Gemini", tr("Check local operations and sales evidence in batches.", "分批核验本地经营和销售证据。")),
            ("Hunter", tr("Look up or verify generic business email for eligible companies as needed.",
                          "按需为通过核验的企业查找或验证通用商务邮箱。")),
            export,
        )
        st.caption(tr("Email checks may run between Gemini batches.", "每批 Gemini 核验后可以按需查邮箱，再继续核验下一批。"))
    else:
        stages = (
            setup,
            ("YouTube Data API / Tavily", tr("Retrieve video metadata, public web pages, or both.",
                                           "按选择查 YouTube 视频、公开网页，或两者。")),
            ("Gemini", tr("Check relevance and, for web pages, publication evidence.",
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
        "Packages · Streamlit displays the UI, Pydantic validates data, HTTPX sends requests, and google-genai "
        "formats Gemini requests over HTTPX. Python json and csv write the exports.",
        "工具包 · Streamlit 显示界面，Pydantic 校验数据，HTTPX 发出网络请求。Gemini 由 google-genai SDK "
        "通过 HTTPX 调用，导出使用 Python 的 json 和 csv。",
    ))
    if mock:
        st.info(tr("This run uses local demo data and makes no external API calls.",
                   "本次使用本地演示数据，第三方 API 调用次数为 0。"))


def show_timeline(entries, tr, format_step):
    if not entries:
        st.caption(tr("Detailed call history is available for runs created after this update.",
                      "运行新版任务后，这里会显示实际步骤和 API 调用记录。"))
        return
    counts = Counter(entry.provider for entry in entries if entry.provider)
    counts_text = " · ".join(f"{label} {counts[name]}" for name, label in PROVIDER_LABELS.items())
    st.caption(tr(f"Actual HTTP attempts · {counts_text}", f"各服务实际请求次数（含重试）· {counts_text}"))
    latest = entries[-1]
    current = format_step(latest.action) if latest.provider is None else tr(
        *OPERATIONS.get(latest.action, OPERATIONS["request"]))
    status = tr(*STATUSES[latest.status])
    st.text(tr(f"Latest · {current} · {status}", f"最近一步 · {current} · {status}"))
    headers = (tr("Order", "序号"), tr("Start", "开始时间"), tr("Tool", "工具"), tr("Operation", "操作"),
               tr("Status", "状态"), "HTTP", tr("Duration", "耗时"))
    rows = []
    for entry in entries[-100:]:
        tool = PROVIDER_LABELS.get(entry.provider, entry.provider) if entry.provider else "Python"
        action = (tr(*OPERATIONS.get(entry.action, OPERATIONS["request"])) if entry.provider
                  else format_step(entry.action))
        finish = entry.finished_seconds
        duration = f"{finish - entry.started_seconds:.1f}s" if finish is not None else "—"
        rows.append(dict(zip(headers, (
            entry.sequence, f"+{entry.started_seconds:.1f}s", tool, action,
            tr(*STATUSES[entry.status]), str(entry.http_status or "—"), duration,
        ))))
    st.dataframe(rows, hide_index=True, height=min(355, 40 + 34 * len(rows)), column_config={
        headers[3]: st.column_config.TextColumn(headers[3], width="large"),
    })
    if len(entries) > 100:
        st.caption(tr("Showing the latest 100 entries. Download research_trace.json for the full timeline.",
                      "界面显示最近 100 条，完整顺序可下载 research_trace.json。"))


def read_trace(directory, manifest):
    if file := manifest.files.get("research_trace.json"):
        try:
            return TRACE_ENTRIES.validate_python(read_items(artifact(directory, file)))
        except (OSError, ValueError, KeyError):
            return []
    return []
