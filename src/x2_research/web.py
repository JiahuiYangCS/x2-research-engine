"""Optional Streamlit interface. The core package remains independent."""
import json
import os
from collections import Counter
from pathlib import Path
from subprocess import SubprocessError
from uuid import uuid4

import streamlit as st
from pandas import DataFrame
from pydantic import ValidationError

from . import web_jobs, web_layout
from .archive_transfer import CONTENT_RETENTION, import_recent_content
from .config import KEY_NAMES, app_root
from .config_manager import ConfigManager
from .content_book import content_book, content_platform
from .core.clean import normalize_url
from .countries import MARKETS, market_label
from .dealer_archive import ArchiveError, DealerArchive
from .dealer_book import dealer_book
from .engine import run_research
from .record_numbers import record_numbers
from .results import artifact, manifests, read_items, read_optional_items, result_timestamp
from .schemas import (
    REQUEST, Blueprint, BriefResult, BusinessRequest, Content, ContentRequest, ContentResult, DealerActivity,
    DealerResult, Manifest, utcnow,
)
from .web_trace import PROVIDER_LABELS as PROVIDERS, read_trace, show_timeline, show_workflow, show_usage
from .web_flow import retrieval_event

BUSINESS_TYPES = {
    "all": ("All types", "所有类型"), "dealer": ("Dealer", "经销商"),
    "distributor": ("Distributor", "分销商"), "agent": ("Agent", "代理商"),
    "wholesaler": ("Wholesaler", "批发商"), "retailer": ("Retailer", "零售商"),
}
CONTENT_TYPES = {
    "all": ("All types", "所有类型"), "long_video": ("Long video", "长视频"),
    "short_video": ("Short video", "短视频"), "article": ("Article", "文章"),
    "discussion": ("Discussion", "讨论帖"),
}
PLATFORMS = {"youtube": ("YouTube", "YouTube"), "web": ("Web", "公开网页"), "all": ("Both", "两者")}
SECTIONS = {
    "search": ("Web Q&A", "联网问答"),
    "business": ("Business Research", "经销商检索"), "content": ("Content Research", "内容检索"),
    "audit": ("Live verification · GPT 6.3", "联网核验 · GPT 6.3"),
    "records": ("Search history", "累计检索记录"),
    "config": ("API Configuration", "API 密钥配置"), "results": ("Results and Exports", "结果与导出"),
    "check": ("System Check", "系统检查"), "integrations": ("Integrations", "上下游对接"),
}
STATUSES = {
    "success": ("Success", "成功"), "partial": ("Partial results", "部分成功"),
    "failed": ("Failed", "失败"), "cancelled": ("Cancelled", "已取消"),
}
LOCAL_ADDRESSES = ("localhost", "127.0.0.1", "::1")
PROGRESS = {
    "Checking previous output bundles": "正在读取同一检索范围的历史结果，用于跳过已见记录。",
    "Loading verified businesses from saved jobs": "正在读取已保存的企业记录，查找可直接复用的结果。",
    "Previous completed tasks in this scope:": "读取到的同范围历史任务数",
    "Loading offline demonstration data": "正在加载离线演示数据。本轮不会向第三方 API 发请求。",
    "Searching for official business websites": "正在通过已配置的搜索服务查找企业官网和销售页面。",
    "Retrieving official pages for domains:": "正在提取官网、业务和联系方式 · 涉及域名数",
    "Web pages selected for retrieval:": "选入正文提取的网页数",
    "Retrieving web pages:": "正在提取网页 · 候选序号",
    "Exa Contents |": "Exa 读取网页正文 ·",
    "Evidence check |": "核对原文与结论 ·",
    "Search round ": "检索轮次 ",
    "Readable pages |": "可读网页 ·",
    "Remaining gaps |": "待补充问题 ·",
    "Tavily search query:": "网页搜索词进度",
    "Web search query:": "网页搜索词进度",
    "Search results from ": "搜索候选返回 · ",
    "Search service unavailable: ": "搜索服务不可用 · ",
    "Web search input: ": "搜索指令 · ",
    "Search plan: ": "可选的网页搜索服务 · ",
    "SearXNG returned no results and reported upstream errors. Skipping remaining calls.": "SearXNG 上游异常且没有返回结果，本次任务将跳过该服务。",
    "Search service skipped: ": "跳过未配置的搜索服务 · ",
    "Calling search service: ": "调用搜索服务 · ",
    "Returned links from ": "服务返回链接 · ",
    "Merged search results: ": "多源合并去重 · ",
    "Extract webpage text: ": "提取网页正文 · ",
    "Extracted webpage text: ": "正文提取结果 · ",
    "Model task: ": "执行模型任务 · ",
    "Model output validated: ": "模型输出通过结构校验 · ",
    "Finding public business email in official pages: ": "从官网查找公开商务邮箱 · ",
    "Business email result: ": "商务邮箱处理结果 · ",
    "Research issue: ": "执行异常 · ",
    "YouTube search input: ": "YouTube 搜索指令 · ",
    "YouTube details input: ": "YouTube 详情请求 · ",
    "Candidate domains selected for page retrieval:": "筛选后准备提取页面的候选域名数",
    "Tavily retrieving official pages for domains:": "Tavily 正在提取首页、业务和联系方式 · 涉及域名数",
    "Readable website pages retrieved:": "成功提取的企业网页数",
    "Domains with readable pages for Gemini:": "有可读证据、可提交 Gemini 核验的候选域名数",
    "Domains with readable pages for model review:": "有可读证据、可提交模型核验的候选域名数",
    "Checking candidate": "正在分批核验企业地区、行业与销售证据 · 候选序号",
    "Looking up a public business email with Hunter": "官网未找到通用商务邮箱，正在通过 Hunter 补查公开地址。",
    "Verifying a public business email with Hunter": "正在用 Hunter 验证找到的商务邮箱。",
    "Businesses retained after evidence checks:": "通过证据核验并保留的企业数",
    "Reusable businesses loaded from history:": "直接复用的历史经销商数",
    "Searching YouTube by view count": "正在通过 YouTube Data API 按播放量寻找近期视频。",
    "Searching recent uploads and popular YouTube videos": "正在通过 YouTube Data API 分别查找最近上传和热门视频。",
    "YouTube video IDs returned in this batch:": "本批 YouTube 搜索返回的视频 ID 数",
    "YouTube videos matching date and type in this batch:": "此批去重后符合日期和类型的 YouTube 视频数",
    "Checking YouTube titles and descriptions with keywords": "改用标题和简介关键词做相关性筛选。",
    "Searching recent public web content": "正在通过已配置的搜索服务查找近期公开网页。",
    "Web pages selected for retrieval with Tavily:": "选入 Tavily 正文提取的网页数",
    "Retrieving Tavily web pages:": "Tavily 正在提取网页 · 候选序号",
    "Verifying webpage relevance and date with Gemini, readable page:": "Gemini 正在核验主题相关性和发布日期证据 · 可读网页序号",
    "Verifying webpage relevance and date:": "模型正在核验主题相关性和发布日期证据 · 可读网页序号",
    "YouTube videos retained before the result limit:": "应用单轮上限前保留的相关 YouTube 视频数",
    "Web results retained before the result limit:": "应用单轮上限前通过核验的网页数",
    "Analyzing video": "正在尝试生成视频分析 · 视频序号",
    "Writing validated output files": "正在写入已校验的 CSV、JSON 和任务清单。",
}
ERRORS = {
    "usage_limit": "Tavily 拒绝了请求（432）。请检查套餐、密钥用量或工作区限制。本任务已跳过该服务。",
    "missing_api_key": "缺少 API Key。请在「API 密钥配置」中填写，或改用模拟模式。",
    "collection_busy": "同一检索范围有任务在运行，结束后可再试。",
    "insufficient_results": "返回了实际找到的有效记录，数量低于请求上限。",
    "no_results": "此轮没有找到符合条件的记录。",
    "incompatible_filter": "查找文章或讨论帖时，请选择「公开网页」或「两者」。",
    "metadata_only": "部分视频无法分析原画面或音频，已基于标题和简介提供参考。",
    "authorization": "服务拒绝请求。请检查密钥、权限或额度。",
    "rate_limited": "第三方服务已限流或用完额度。",
    "timeout": "第三方服务请求超时。",
}
EMAIL_STATUSES = {
    "verified": ("Verified", "已验证"), "unverified": ("Unverified", "未验证"),
    "not_found": ("Not found", "未找到"), "unknown": ("Inconclusive check", "查询或核验未确认"),
    "catch_all": ("Catch-all domain", "域名接受任意邮箱"), "risky": ("Risky", "有风险"),
    "invalid": ("Invalid", "无效"),
}
PROGRESS_PHASES = (
    (20, ("Checking previous", "Loading offline", "Loading verified"), ("Loading search scope", "读取检索范围")),
    (35, ("Searching", "Web search query", "YouTube video IDs"), ("Searching sources", "搜索来源")),
    (55, ("Retrieving official", "Retrieving web", "Tavily retrieving", "Retrieving Tavily", "YouTube videos matching"),
     ("Retrieving candidate details", "读取候选详情")),
    (75, ("Checking candidate", "Verifying webpage", "Analyzing video", "Checking YouTube"),
     ("Checking evidence and relevance", "核验来源与相关性")),
    (90, ("Writing validated",), ("Writing exports", "整理并保存结果")),
)
CANDIDATE_OUTCOMES = {
    "found": ("Found", "已找到"), "checking": ("Checking", "正在核验"),
    "kept": ("Kept", "保留"), "excluded": ("Excluded", "已排除"),
    "unavailable": ("Could not verify", "未能核验"), "pending": ("Not checked", "未核验"),
}
CANDIDATE_REASONS = {
    "duplicate_content": ("Duplicate page text", "正文与已读页面相同"),
    "search_result": ("Returned by search", "由搜索返回"),
    "history": ("Matches an earlier result", "与历史结果重复"),
    "duplicate": ("Same company already found in this run", "本轮已找到同一家公司"),
    "directory": ("Directory, marketplace, or social platform", "属于目录、平台或社交网站"),
    "candidate_limit": ("Found; not reached within this run's review limit", "已搜到，排在本轮核验名额之后"),
    "result_limit": ("Outside the requested result limit", "超出本轮返回上限"),
    "queued_for_next_run": ("Verified and saved for the next batch", "已核验并保存，下一轮优先收录"),
    "reused_content_queue": ("Loaded from the verified queue", "从已核验队列收录"),
    "page_unavailable": ("No readable source page", "没有可核验的网页正文"),
    "verification_unavailable": ("Verification service did not return usable evidence", "核验服务未返回可用结果"),
    "business_evidence": ("Required market and sales evidence", "核对目标市场和销售证据"),
    "missing_market_evidence": ("Local operations could not be confirmed on the source pages", "来源网页缺少目标市场的本地经营证据"),
    "missing_sales_evidence": ("Sales of the requested products could not be confirmed", "来源网页缺少销售所查产品的证据"),
    "not_a_seller": ("The pages did not show a qualifying seller", "网页主要是目录、资讯、培训或服务，没有显示符合条件的销售业务"),
    "unverified_source": ("Source excerpt could not be verified", "来源原文无法核实"),
    "business_type": ("Different business type", "不符合所选企业类型"),
    "video_details": ("YouTube video details", "YouTube 视频详情"),
    "date_or_type": ("Outside the date or type filters", "日期、发布日期证据或内容类型不符合要求"),
    "relevance": ("Topic relevance check", "主题相关性核验"),
    "passed_checks": ("Passed the checks for this run", "通过本轮核验"),
    "unfinished": ("Review did not finish", "本轮未完成核验"),
    "cached_rejection": ("Reused a recent decision to exclude this candidate", "复用近期排除记录，未重复核验"),
    "reused_history": ("Reused a saved verified business", "复用历史已核验企业"),
}


def explain_empty_dealer_job(manifest, stats, tr):
    no_new = stats.get("discovery_outcome") == "no_new_results"
    st.markdown(tr("**Why this search returned 0 businesses**", "**为什么这轮没有经销商结果**"))
    if no_new:
        st.info(tr(
            "Search completed. New-only mode returns businesses whose local operation and sales could be verified and that were not in this search's history.",
            "检索已完成。「只返回新发现」只收录同时满足三个条件的企业：有目标市场的本地经营证据、有销售所查产品的证据、没有在同范围历史中出现过。",
        ))
    elif manifest.errors and any(error.code != "no_results" for error in manifest.errors):
        st.info(tr(
            "A search or verification step ran into an error. The warnings above explain what stopped or limited this run.",
            "搜索或核验遇到问题。请查看上方警告，了解这轮在哪个环节受影响。",
        ))
    else:
        st.info(tr(
            "The pages reviewed did not provide enough evidence for a business to qualify under these settings.",
            "已检查的网页没有提供足够证据，能在这些条件下确认一家经销商。",
        ))

    states = stats.get("candidate_states", {})
    stages = []
    if states:
        seen = sum(states.values())
        stages.append(tr(f"Search found {seen} candidates", f"搜索发现 {seen} 个候选"))
    for key, en, zh in (
        ("candidate_domains", "selected for page retrieval", "安排提取网页"),
        ("readable_domains", "with readable pages", "有可读网页"),
        ("dealer_decisions", "screened by model", "完成模型核验"),
    ):
        if key in stats:
            count = stats[key]
            stages.append(tr(f"{count} {en}", f"{count} 个{zh}"))
    if stages:
        st.caption(" → ".join(stages))

    reasons = stats.get("candidate_reasons", {})
    if reasons:
        reason_labels = {
            **CANDIDATE_REASONS,
            "business_evidence": ("Insufficient evidence of local operation or sales", "未能确认本地经营或产品销售"),
            "candidate_limit": ("Queued beyond this run's review limit", "排在本轮核验名额之后，未核验"),
        }
        for reason, count in sorted(reasons.items(), key=lambda pair: -pair[1]):
            label = tr(*reason_labels.get(reason, ("Other review outcome", "其他核验情况")))
            st.write(tr(f"{count} · {label}", f"{count} 个 · {label}"))
    elif "candidate_domains" in stats:
        st.caption(tr("This run did not save a breakdown of candidate decisions.", "这份旧记录没有保存逐项原因。"))

    if no_new:
        st.write(tr(
            "To see previously discovered businesses, turn off New discoveries only or open an earlier result under Results and Exports.",
            "想找到已经发现的公司，可以关闭「只返回新发现」重新检索，或到「结果与导出」打开历史记录。",
        ))
    if reasons.get("candidate_limit"):
        st.write(tr(
            "Raise the maximum results per run to send more candidates through verification.",
            "如果有候选因名额而未核验，可以调高「每次最多返回几条」，让更多候选进入核验。",
        ))
    if no_new or all(error.code == "no_results" for error in manifest.errors):
        st.write(tr(
            "To find more businesses, try a related product term, such as FPV parts, TinyWhoop, or FPV goggles for this market.",
            "想扩大覆盖面，可以用相邻产品词再搜，例如 FPV 配件、TinyWhoop 或 FPV 眼镜。",
        ))


def register_labels(tr):
    return {
        "new": tr("Green · First confirmed in the latest run", "绿色 · 最近一轮首次确认"),
        "old": tr("Blue · Confirmed in an earlier run", "蓝色 · 此前已确认"),
        "invalid": tr("Yellow · Found but not included", "黄色 · 搜到但未收录"),
    }


def register_filter(label, options, key, tr, format_func=str):
    return st.multiselect(label, options, format_func=format_func, placeholder=tr("All", "全部"), key=key, persist_state="session")


def register_table(rows, labels, columns, key, tr):
    counts = Counter(row["_kind"] for row in rows)
    st.caption(" · ".join(f"{label} {counts[kind]}" for kind, label in labels.items()))
    keyword = st.text_input(tr("Search records", "在累计记录中查找"), key=f"{key}-keyword", persist_state="session").strip().casefold()
    if keyword:
        rows = [row for row in rows if any(keyword in str(value).casefold() for field, value in row.items()
                                           if field != "_kind")]
    if not rows:
        st.info(tr("No records match these filters.", "没有符合当前筛选条件的记录。"))
        return []
    colors = {"new": "#dcfce7", "old": "#dbeafe", "invalid": "#fef3c7"}
    order = {kind: index for index, kind in enumerate(labels)}
    rows.sort(key=lambda row: (order[row["_kind"]], row["name"].casefold(), row["record_id"]))
    size = 100
    page = 1
    if len(rows) > size:
        page = st.number_input(tr("Page", "页码"), min_value=1, max_value=(len(rows) + size - 1) // size,
                               step=1, key=f"{key}-page")
    start = (page - 1) * size
    visible = rows[start:start + size]
    st.caption(tr(f"Showing {start + 1}–{start + len(visible)} of {len(rows)} matching records",
                  f"显示第 {start + 1}–{start + len(visible)} 条，共 {len(rows)} 条匹配记录"))
    frame = DataFrame(visible)
    frame.insert(0, "number", range(start + 1, start + len(frame) + 1))
    styling = frame.drop(columns="_kind").style.apply(
        lambda row: [f"background-color: {colors[frame.at[row.name, '_kind']]}; color: #18212f"] * len(row), axis=1,
    )
    st.dataframe(styling, hide_index=True, height=450, column_config={
        "number": st.column_config.NumberColumn(tr("No.", "序号"), width="small", format="%d"),
        "group": st.column_config.TextColumn(tr("Color and meaning", "颜色与含义"), width="medium"),
        "link": st.column_config.LinkColumn(tr("Link", "链接"), display_text=tr("Open", "打开链接")),
        "reason": st.column_config.TextColumn(tr("Why it was not included", "未收录原因"), width="large"),
        "record_id": st.column_config.TextColumn(tr("Record number", "记录编号"), width="small"),
        **columns,
    })
    return visible


def candidate_note(item, tr):
    if item.reason == "queued_for_next_run":
        return tr(*CANDIDATE_REASONS[item.reason])
    outcome = tr(*CANDIDATE_OUTCOMES[item.outcome])
    if item.reason == "business_evidence" and item.outcome == "excluded":
        return tr("Local operations or sales evidence could not be confirmed", "未能确认本地经营或销售证据")
    detail = tr(*CANDIDATE_REASONS.get(item.reason, ("", "")))
    return f"{outcome} · {detail}" if detail else outcome


def display_dealer_book(roots, tr, number_root):
    entries, latest_job_id = dealer_book(roots)
    labels = register_labels(tr)
    st.subheader(tr("Dealer records", "累计经销商记录"))
    st.caption(tr(
        "Filter by country, business type, industry or status. Yellow rows show why they were not included.",
        "可按国家、企业类型、行业和状态筛选。黄色行会写明未收录原因。",
    ))
    if not entries:
        st.info(tr("No live dealer records are available in this session.", "当前会话暂无实查经销商记录。"))
        return
    numbers = record_numbers(number_root, "D", (entry.record_id for entry in entries))
    country_codes = sorted({entry.country for entry in entries})
    business_types = sorted({entry.dealer.business_type if entry.dealer else "unknown" for entry in entries})
    industries = sorted({industry for entry in entries for industry in entry.industries}, key=str.casefold)
    country, kind, industry, status = st.columns(4)
    with country:
        selected = register_filter(tr("Country", "国家"), country_codes, "dealer-book-countries", tr,
                                   lambda code: tr(market_label(code), market_label(code, True)) if code in MARKETS else code)
    type_name = lambda code: tr(*BUSINESS_TYPES.get(code, ("Unconfirmed", "未确认类型")))
    with kind:
        selected_types = register_filter(tr("Business type", "企业类型"), business_types, "dealer-book-types", tr, type_name)
    with industry:
        selected_industries = register_filter(tr("Industry", "行业"), industries, "dealer-book-industries", tr)
    with status:
        selected_statuses = register_filter(tr("Status", "状态"), tuple(labels), "dealer-book-status", tr, labels.__getitem__)
    table, by_record = [], {}
    for entry in entries:
        row = entry.dealer
        business_type = row.business_type if row else "unknown"
        category = "invalid" if row is None else "new" if entry.first_job_id == latest_job_id else "old"
        if ((selected and entry.country not in selected) or (selected_types and business_type not in selected_types)
                or (selected_industries and not entry.industries.intersection(selected_industries))
                or (selected_statuses and category not in selected_statuses)):
            continue
        activity = entry.activity
        record_id = numbers[str(entry.record_id)]
        if row:
            by_record[record_id] = entry
        table.append({
            "name": entry.label, "group": labels[category], "email": (row.email or "—") if row else "—",
            "email_status": tr(*EMAIL_STATUSES[row.email_status]) if row else "—",
            "activity": f"{activity.published_on} · {activity.quote}" if activity else "—",
            "country": entry.country, "type": type_name(business_type), "industry": ", ".join(sorted(entry.industries)),
            "link": entry.url, "reason": candidate_note(entry.rejection, tr) if entry.rejection else "—",
            "checked": (row.collected_at if row else entry.rejection.observed_at).date().isoformat(),
            "record_id": record_id, "_kind": category,
        })

    visible = register_table(table, labels, {
        "name": st.column_config.TextColumn(tr("Company", "公司名"), width="medium"),
        "email": st.column_config.TextColumn(tr("Business email", "商务邮箱"), width="medium"),
        "email_status": tr("Email status", "邮箱状态"),
        "activity": st.column_config.TextColumn(tr("Business updates", "运营动态"), width="large"),
        "country": tr("Country", "国家"),
        "type": tr("Business type", "企业类型"), "industry": tr("Industry", "行业"),
        "checked": tr("Last checked", "最近核验日期"),
    }, "dealer-book", tr)
    by_record = {row["record_id"]: by_record[row["record_id"]] for row in visible if row["record_id"] in by_record}
    if not by_record:
        return
    key = st.selectbox(
        tr("Company details", "查看公司详情"), tuple(by_record),
        format_func=lambda row_id: f"{row_id} · {by_record[row_id].label} ({by_record[row_id].country})",
        key="dealer-book-company",
    )
    entry = by_record[key]
    row = entry.dealer
    if row.phone:
        st.text(tr("Phone · ", "电话 · ") + row.phone)
    for label, url in (
        (tr("Website", "打开官网"), entry.url),
        (tr("Contact page", "打开联系页"), row.contact_url),
        (tr("Email source", "查看邮箱来源"), next(iter(row.email_source_urls), None)),
    ):
        if safe_url := normalize_url(url):
            st.link_button(label, safe_url)
    if activity := entry.activity:
        st.text(f"{activity.published_on} · {activity.quote}")
        if safe_url := normalize_url(activity.source_url):
            st.link_button(tr("View update source", "查看运营动态来源"), safe_url)


def display_dealer_results(rows, directory, manifest, tr):
    if not rows:
        return
    columns = {"name": tr("Company", "公司名"), "country": tr("Country", "国家")}
    if manifest.is_mock:
        st.dataframe([{field: row[field] for field in columns} for row in rows], hide_index=True, column_config=columns)
        return
    activities = {str(item.company_id): item for item in read_optional_items(
        directory, manifest, "dealer_activity.json", DealerActivity,
    )}
    table = []
    for row in rows:
        activity = activities.get(row["company_id"])
        table.append({
            "name": row["name"], "email": row.get("email"),
            "email_status": tr(*EMAIL_STATUSES[row["email_status"]]),
            "activity": f"{activity.published_on} · {activity.quote}" if activity else None,
            "country": row["country"], "website": normalize_url(row["website"]),
            "contact_url": normalize_url(row.get("contact_url")),
            "activity_url": normalize_url(activity.source_url) if activity else None,
        })
    st.dataframe(table, hide_index=True, column_config={
        **columns, "email": tr("Business email", "商务邮箱"), "email_status": tr("Email status", "邮箱状态"),
        "activity": st.column_config.TextColumn(tr("Business updates", "运营动态"), width="large"),
        "website": st.column_config.LinkColumn(tr("Website", "官网"), display_text=tr("Open", "打开")),
        "contact_url": st.column_config.LinkColumn(tr("Contact page", "联系页"), display_text=tr("Open", "打开")),
        "activity_url": st.column_config.LinkColumn(tr("Update source", "动态来源"), display_text=tr("Open", "打开")),
    })


def display_content_detail(item, brief, tr):
    if brief and brief.analysis_status == "video_analyzed":
        st.caption(tr("Based on available video frames and audio", "基于实际读取到的视频画面或音频"))
        for label, value in (
            (tr("What happens", "视频内容与叙事"), brief.narrative_structure),
            (tr("Opening hook", "开场"), brief.hook),
            (tr("Visual style", "画面风格"), brief.visual_style),
            (tr("Camera work", "镜头与运镜"), "\n".join(brief.camera_techniques)),
            (tr("Editing and transitions", "剪辑与转场"), brief.editing_style),
            (tr("Music, speech and sound", "配乐、人声与音效"), brief.audio_style),
            (tr("Product presentation", "产品呈现"), brief.product_presentation),
        ):
            if value:
                st.markdown(f"**{label}**")
                st.text(value)
        if brief.key_moments:
            st.markdown(tr("**Storyboard by timestamp**", "**按时间查看分镜**"))
            for moment in brief.key_moments:
                st.text(f"{moment.timestamp}\n{moment.observation}")
    if item.description:
        st.markdown(tr("**Webpage summary**", "**网页内容摘要**") if item.platform == "web"
                    else tr("**Publisher’s description**", "**发布者简介**"))
        st.text(item.description)
    if item.content_type not in {"article", "discussion"} and not (brief and brief.analysis_status == "video_analyzed"):
        st.caption(tr("No analysis of the original video is saved for this result.",
                      "这条结果暂无已保存的原视频画面和声音分析。"))
    elif not item.description and not brief:
        st.caption(tr("No summary was saved for this result.", "这条结果暂无已保存的正文摘要。"))


def display_content_results(rows, directory, manifest, tr):
    if not rows:
        return
    table_rows = rows
    if manifest.is_mock:
        table_rows = [{field: value for field, value in row.items()
                       if field not in {"url", "source_urls", "thumbnail_url"}} for row in rows]
    st.dataframe(table_rows, hide_index=True, column_config={
        "title": tr("Title", "标题"), "url": st.column_config.LinkColumn(tr("Link", "链接")),
        "description": st.column_config.TextColumn(tr("Summary or publisher’s description", "摘要或发布者简介"),
                                                   width="large"),
        "source_urls": tr("Source links", "来源链接"),
        "published_at": tr("Publication date", "发布日期"), "views": tr("Views", "播放量"),
        "analysis_status": tr("Analysis status", "分析状态"),
    })
    items = {row["content_id"]: Content.model_validate(row) for row in rows}
    selected = st.selectbox(
        tr("View content details", "查看内容详情"), tuple(items),
        format_func=lambda key: items[key].title, key=f"content-detail-{manifest.job_id}",
    )
    item = items[selected]
    briefs = read_optional_items(directory, manifest, "briefs.json", Blueprint)
    display_content_detail(item, next((brief for brief in briefs if brief.content_id == item.content_id), None), tr)


def display_content_book(roots, tr, number_root):
    entries, latest_job_id = content_book(roots)
    numbers = record_numbers(number_root, "C", (entry.record_id for entry in entries))
    labels = register_labels(tr)
    st.subheader(tr("Content records", "累计内容记录"))
    st.caption(tr("Filter by platform, content type, topic or status. YouTube records cover the most recent 30 days.",
                  "可按平台、内容类型、主题和状态筛选。YouTube 显示最近 30 天的检索记录。"))
    cutoff = utcnow() - CONTENT_RETENTION
    rows = []
    by_record = {}
    type_labels = {**CONTENT_TYPES, "video": ("Video", "视频"),
                   "short_video_candidate": ("Possible short video", "疑似短视频"),
                   "unknown": ("Unconfirmed", "未确认类型")}
    for entry in entries:
        item = entry.content
        platform = item.platform if item else content_platform(entry.url)
        stamp = item.collected_at if item else entry.candidate.observed_at
        if platform == "youtube" and stamp <= cutoff:
            continue
        kind = item.content_type if item else "unknown"
        category = "invalid" if item is None else "new" if entry.first_job_id == latest_job_id else "old"
        record_id = numbers[str(entry.record_id)]
        if item:
            by_record[record_id] = entry
        rows.append({
            "name": entry.label, "group": labels[category], "platform": platform, "type": kind,
            "topic": sorted(entry.topics, key=str.casefold), "creator": (item.creator or "—") if item else "—",
            "link": entry.url, "reason": candidate_note(entry.candidate, tr) if entry.candidate else "—",
            "checked": stamp.date().isoformat(), "record_id": record_id, "_kind": category,
        })
    if not rows:
        st.info(tr("No saved live content records are available.", "暂无已保存的实查内容记录。"))
        return
    platform_filter, type_filter, topic_filter, status_filter = st.columns(4)
    with platform_filter:
        platforms = register_filter(tr("Platform", "平台"), sorted({row["platform"] for row in rows}),
                                    "content-book-platforms", tr, lambda key: tr(*PLATFORMS[key]))
    with type_filter:
        types = register_filter(tr("Content type", "内容类型"), sorted({row["type"] for row in rows}),
                                "content-book-types", tr, lambda key: tr(*type_labels[key]))
    with topic_filter:
        topics = register_filter(tr("Topic", "主题"), sorted({topic for row in rows for topic in row["topic"]}, key=str.casefold),
                                 "content-book-topics", tr)
    with status_filter:
        statuses = register_filter(tr("Status", "状态"), tuple(labels), "content-book-status", tr, labels.__getitem__)
    visible = []
    for row in rows:
        if ((platforms and row["platform"] not in platforms) or (types and row["type"] not in types)
                or (topics and not set(row["topic"]).intersection(topics)) or (statuses and row["_kind"] not in statuses)):
            continue
        visible.append({**row, "platform": tr(*PLATFORMS[row["platform"]]), "type": tr(*type_labels[row["type"]]),
                        "topic": ", ".join(row["topic"])})
    page_rows = register_table(visible, labels, {
        "name": st.column_config.TextColumn(tr("Title", "标题"), width="large"),
        "platform": tr("Platform", "平台"), "type": tr("Content type", "内容类型"),
        "topic": tr("Topic", "主题"), "creator": tr("Creator", "发布者"), "checked": tr("Last seen", "最近发现日期"),
    }, "content-book", tr)
    available = tuple(row["record_id"] for row in page_rows if row["record_id"] in by_record)
    if available:
        selected = st.selectbox(
            tr("View saved content details", "查看已保存的内容详情"), available,
            format_func=lambda key: f"{key} · {by_record[key].label}", key="content-book-detail",
        )
        entry = by_record[selected]
        display_content_detail(entry.content, entry.brief, tr)


def display_result(directory, manifest, stats, tr, *, details=None):
    if details is None:
        status = tr(*STATUSES[manifest.status])
        st.subheader(f"{status} · {manifest.result_count} " + tr("results", "条结果"))
        details = st.expander(tr("Search details", "检索详情"))
    with details:
        st.caption(tr("Mock Mode · fictional records", "模拟模式 · 演示数据") if manifest.is_mock
                   else tr("Live Mode", "实查模式"))
        st.caption(f"Job ID · {manifest.job_id}")
        if "history_runs" in stats:
            st.caption(tr(
                f"Used {stats['history_runs']} related runs · {stats['skipped_seen']} seen candidates skipped",
                f"参考 {stats['history_runs']} 次同范围任务 · 跳过 {stats['skipped_seen']} 个已见候选",
            ))
        if stats.get("text_provider") and stats.get("text_model"):
            model = f"{PROVIDERS.get(stats['text_provider'], stats['text_provider'])} / {stats['text_model']}"
            st.caption(tr(f"Text model used for this task · {model}", f"本轮实际使用的文本模型 · {model}"))
        show_search_contributions(stats, tr)
    empty_dealer_job = manifest.task_type == "business" and not manifest.is_mock and manifest.result_count == 0
    if not empty_dealer_job and not manifest.result_count and manifest.status == "success":
        reasons = stats.get("candidate_reasons", {})
        excluded, pending = reasons.get("relevance", 0), reasons.get("candidate_limit", 0)
        dated = reasons.get("date_or_type", 0)
        st.info(tr("No new matches. Try a longer date range or a broader topic.",
                   "本轮没有新的匹配内容。可延长回溯天数或放宽主题。"))
        if excluded or pending or dated:
            st.caption(tr(f"Topic not confirmed {excluded} · Date or type excluded {dated} · Not reviewed {pending}",
                          f"主题未确认 {excluded} 条 · 日期或类型不符 {dated} 条 · 超出本次核验数量 {pending} 条"))
    if reused := stats.get("reused_queued_content"):
        st.caption(tr(f"Included {reused} results from the verified queue.",
                      f"本轮从已核验队列收录了 {reused} 条。"))
    if queued := stats.get("queued_content"):
        st.info(tr(f"{queued} verified results are saved for the next batch with the same search.",
                   f"还有 {queued} 条已核验结果，保持检索条件不变，下一轮会优先收录。"))
    for error in manifest.errors:
        message = tr(error.message, ERRORS.get(error.code, error.message))
        st.warning(f"{error.provider or error.code} · {message}")
    if empty_dealer_job:
        explain_empty_dealer_job(manifest, stats, tr)
    if directory is None:
        return
    item_file = "dealers.json" if manifest.task_type == "business" else "content.json"
    rows = read_items(artifact(directory, manifest.files[item_file]))
    if manifest.is_mock:
        st.info(tr(
            "These results use sample data. Exports include .example placeholders for testing.",
            "这是模拟结果。导出文件中的 .example 地址是供测试用的占位符。",
        ))
    if rows and not manifest.is_mock:
        from .web_audit import panel as audit_panel, prompt_for
        request = {}
        if "request.json" in manifest.files:
            request = json.loads(artifact(directory, manifest.files["request.json"]).read_text(encoding="utf-8"))
        data = json.loads(artifact(directory, manifest.files[item_file]).read_text(encoding="utf-8"))
        audit_panel(data, prompt_for(request), live=True)
    if manifest.task_type == "business":
        display_dealer_results(rows, directory, manifest, tr)
        if "sales_evidence.json" in manifest.files:
            evidence = read_items(artifact(directory, manifest.files["sales_evidence.json"]))
            companies = {r["company_id"]: r["name"] for r in rows}
            with st.expander(tr("Verified page excerpts", "官网原文与来源")):
                for record in evidence:
                    st.text(companies.get(record["company_id"], "") + " · " + ", ".join(record["discovered_by"]))
                    for citation in record["citations"]:
                        st.text(citation.get("supports", "") + " · " + citation["quote"])
                        if safe_url := normalize_url(citation.get("url")):
                            st.link_button(safe_url[:85], safe_url)
    else:
        display_content_results(rows, directory, manifest, tr)
    downloads = sorted(manifest.files.items(), key=lambda item: item[0] in ("request.json", "manifest.json"))
    with st.expander(tr("Download results", "下载检索结果")), st.container(horizontal=True):
        for name, file in downloads:
            st.download_button(
                name, artifact(directory, file).read_bytes(), file_name=name, icon=":material/download:",
                mime="text/csv" if name.endswith(".csv") else "application/json",
                on_click="ignore", key=f"download-{manifest.job_id}-{name}",
            )


def select_country(tr, chinese):
    other = tr("Other country or region", "其他国家或地区")
    country = st.selectbox(
        tr("Target country or region", "目标国家或地区"), (*MARKETS, "other"),
        format_func=lambda code: other if code == "other" else market_label(code, chinese),
        key="business-country-list", persist_state="session",
    )
    if country == "other":
        country = st.text_input(tr("Two-letter ISO code", "两位 ISO 国家代码"), max_chars=2,
                                placeholder=tr("e.g. AU for Australia", "例如 AU 代表澳大利亚"),
                                key="business-other", persist_state="session")
        st.caption(tr("Other markets use the English search templates.",
                      "其他市场使用英文搜索模板。"))
    return country


def research_form(kind, tr, chinese, *, modes, live_default, default_platform="youtube"):
    # Keep filters reactive so their labels and the draft survive section switches.
    def field(name):
        return dict(key=f"{kind}-{name}", persist_state="session")

    business = kind == "business"
    params = {"task_type": kind}
    st.html("""<style>
        .st-key-x2-task-composer [data-testid="stTextAreaRootElement"] {
            border:0; background:transparent; box-shadow:none}
        .st-key-x2-task-composer textarea {padding:5px 3px; font:inherit; font-size:16px}
        .st-key-x2-task-composer .st-key-business-submit,
        .st-key-x2-task-composer .st-key-content-submit {margin-left:auto}
        @media (max-width:560px) {
            .st-key-x2-task-composer {padding:12px}
            .st-key-x2-task-composer [data-testid="stHorizontalBlock"] {gap:6px}
            .st-key-x2-task-composer button {padding-inline:7px}
            .st-key-x2-task-composer button p {font-size:13px}
            .st-key-x2-task-composer [data-has-shortcut] > span:has([data-testid="stIconMaterial"]) {display:none}
        }
    </style>""")
    with st.container(key="x2-task-composer", border=True):
        if business:
            goal = st.text_area(
                tr("Dealer search goal", "经销商检索目标"), height=96, max_chars=500,
                placeholder=tr("Describe the dealers you need, or leave blank to search by market and industry.",
                               "想找哪类经销商？例如，寻找有实体门店、在售 FPV 配件的商家。留空按地区和行业搜索。"),
                label_visibility="collapsed", **field("goal"))
        else:
            params["topic"] = st.text_area(
                tr("Topic", "主题"), "FPV drone", height=96, max_chars=150,
                placeholder=tr("Enter a topic, such as FPV building tutorials", "想看什么主题？例如，FPV 穿越机装机教程"),
                label_visibility="collapsed", **field("topic"))
        with st.container(horizontal=True, vertical_alignment="center"):
            if business:
                market = st.session_state.get("business-country-list", "JP")
                region = market_label(market, chinese) if market in MARKETS else tr("Other market", "其他地区")
                with st.popover(region, icon=":material/language:", key="business-location"):
                    params["country"] = select_country(tr, chinese)
                    params["industry"] = st.text_input(tr("Industry", "行业"), "FPV drone",
                                                       max_chars=150, **field("industry"))
                    params["business_type"] = st.selectbox(
                        tr("Business type", "企业类型"), tuple(BUSINESS_TYPES),
                        format_func=lambda value: tr(*BUSINESS_TYPES[value]), **field("type"))
            else:
                platform = st.session_state.get("content-platform", default_platform)
                days = st.session_state.get("content-days", 30)
                platform_label = tr("YouTube + Web", "YouTube + 网页") if platform == "all" else tr(*PLATFORMS[platform])
                with st.popover(platform_label + tr(f" · {days} days", f" · {days} 天"),
                                icon=":material/language:", key="content-source"):
                    params["platform"] = st.selectbox(
                        tr("Platform", "平台"), tuple(PLATFORMS), index=tuple(PLATFORMS).index(default_platform),
                        format_func=lambda value: tr(*PLATFORMS[value]), **field("platform"))
                    params["days"] = st.selectbox(tr("Lookback days", "回溯天数"), (7, 30, 90), index=1, **field("days"))
                    params["content_type"] = st.selectbox(
                        tr("Content type", "内容类型"), tuple(CONTENT_TYPES),
                        format_func=lambda value: tr(*CONTENT_TYPES[value]), **field("type"))
            with st.popover(tr("Search settings", "检索设置"), icon=":material/tune:", key=f"{kind}-options"):
                mode = st.radio(tr("Mode", "模式"), modes, index=int(live_default),
                                horizontal=True, **field("mode"),
                                format_func=lambda value: tr("Mock Mode", "模拟模式") if value == "mock"
                                else tr("Live Mode", "实查模式"))
                params["limit"] = st.number_input(
                    tr("Maximum results per run", "每次最多返回几条"), 1, 25, 10, **field("limit"))
                params["only_new"] = st.checkbox(
                    tr("Only return new discoveries", "只返回新发现"), value=True, **field("only-new"),
                    help=(tr("Turn off to reuse matching businesses verified in the last 7 days before searching again.",
                             "关闭后优先复用最近 7 天内已核验且符合条件的记录，数量不够再联网查。")
                          if business else tr("Skip records already exported for the same topic.",
                                              "跳过同一主题下已导出的记录。")))
                if business:
                    params["find_email"] = st.checkbox(tr("Find business emails", "查找商务邮箱"), True, **field("email"))
                    params["verify_email"] = st.checkbox(
                        tr("Verify with Hunter if configured", "已配置 Hunter 时验证邮箱"), True, **field("verify"))
                    st.caption(tr("The following limits apply when a goal is entered.", "填写检索目标后启用以下限制。"))
                    rounds = st.number_input(tr("Agent rounds", "最多搜索轮数"), 1, 4, 3, **field("rounds"))
                    calls = st.number_input(tr("Agent call budget", "外部请求次数上限"), 1, 150, 45, **field("calls"))
                    if goal.strip():
                        params["agent"] = dict(goal=goal, rounds=rounds, max_calls=calls)
                else:
                    params["analyze_top"] = st.number_input(
                        tr("Videos to analyze in detail", "最多详细分析几个视频"), 0, 25, 10, **field("analyze"),
                        help=tr("Prioritize YouTube videos up to 20 minutes. Uses Gemini quota. Set 0 to skip.",
                                "优先分析不超过 20 分钟的 YouTube 视频，消耗 Gemini 额度。设为 0 可跳过。"))
                params["notes"] = st.text_area(tr("Notes", "补充要求"), max_chars=1000, **field("notes"))
            submitted = st.button(tr("Run Research", "开始检索"), type="primary", icon=":material/arrow_upward:",
                                  icon_position="right", key=f"{kind}-submit", disabled=web_jobs.pending(kind))
    summary = [tr("Live search · uses quota", "联网实查 · 消耗额度") if mode == "live"
               else tr("Sample data", "模拟模式")]
    if business:
        summary.append(params["industry"][:32].replace("[", "［").replace("]", "］"))
    limit = params["limit"]
    summary.append(tr(f"Up to {limit} results", f"最多 {limit} 条"))
    if params["only_new"]:
        summary.append(tr("New only", "只返回新发现"))
    st.caption(" · ".join(summary))
    if submitted:
        try:
            REQUEST.validate_python(params)
        except ValidationError:
            st.warning(tr("Check the market code and industry." if business else "Enter a topic.",
                          "请检查地区代码和行业。" if business else "请填写检索主题。"))
            return None
        return params, mode == "mock"
    return None


def configuration(manager, tr):
    from .web_link import personal_settings
    from .session_keys import current
    status = manager.status()
    st.code(status["config_file"], language=None)
    st.caption(tr("This .env file is shared with the TUI. The .env.example file is a template. Exa requires an API key. "
                  "SearXNG requires a base URL with JSON output enabled. Vane requires a base URL with chat and embedding models configured.",
                  "此 .env 文件与终端菜单共用。.env.example 是示例模板。Exa 需要 API Key，SearXNG 需要开启 JSON 输出的服务地址，Vane 需要已配置聊天及嵌入模型的服务地址。"))
    rows = [
        {tr("Service", "服务"): PROVIDERS[name],
         tr("Configuration", "配置状态"): tr("Configured", "已配置") if state["configured"] else tr("Missing", "未配置"),
         tr("Source", "来源"): tr("Your key", "本次会话") if name in current().names else {"environment": tr("Environment", "系统环境变量"),
                                 "local": tr("Local file", "本地文件"), None: "—"}[state["source"]]}
        for name, state in status["services"].items()
    ]
    if st.get_option("server.address") in LOCAL_ADDRESSES:
        from .web_audit import _default_api_key, local_subscription
        configured = bool(current().get("openai") or _default_api_key(local_subscription()))
        rows.append({tr("Service", "服务"): "OpenAI API",
                     tr("Configuration", "配置状态"): tr("Configured", "已配置") if configured else tr("Missing", "未配置"),
                     tr("Source", "来源"): tr("Your key", "本次会话") if current().get("openai") else
                     tr("User environment", "用户环境变量") if configured else "—"})
    st.dataframe(rows, hide_index=True, height="content")
    st.caption(tr(f"Active text model · {status['models']['text_provider']}/{status['models']['text']}",
                  f"当前文本模型 · {status['models']['text_provider']}/{status['models']['text']}"))
    st.caption(tr(f"Gemini video request timeout · {status['video_timeout_seconds']} seconds",
                  f"Gemini 视频请求超时 · {status['video_timeout_seconds']} 秒"))
    if st.get_option("server.address") not in LOCAL_ADDRESSES:
        st.info(tr("Use the local CLI or TUI to manage keys on this deployment.",
                   "此部署的密钥请通过本机命令行或终端菜单管理。"))
        return
    personal_settings(tr)
    st.divider()
    st.subheader(tr("Local defaults", "本机长期配置"))
    try:
        with st.form("save-keys", clear_on_submit=True):
            st.caption(tr("Enter only the keys or service URLs you want to set or replace.", "只填要新增或替换的密钥或服务地址。"))
            values = {env: st.text_input(PROVIDERS[provider] + (" URL" if provider in ("searxng", "vane") else ""), type="password", key=f"secret-{env}")
                      for provider, env in KEY_NAMES.items()}
            if st.form_submit_button(tr("Save keys", "保存密钥")):
                manager.update({key: value for key, value in values.items() if value.strip()})
                st.rerun()
        provider = st.selectbox(tr("Stored key to delete", "要删除的本地密钥"),
                                list(KEY_NAMES), format_func=PROVIDERS.__getitem__)
        confirmed = st.checkbox(tr("Confirm delete local key", "确认删除本地密钥"))
        if st.button(tr("Delete key", "删除密钥"), disabled=not confirmed):
            manager.update({KEY_NAMES[provider]: None})
            st.rerun()
        with st.form("models"):
            text_model = st.text_input(tr("Gemini text model", "Gemini 文本模型"), status["models"]["gemini_text"])
            deepseek_model = st.text_input(tr("DeepSeek text model", "DeepSeek 文本模型"), status["models"]["deepseek"])
            video_model = st.text_input(tr("Gemini video model", "Gemini 视频模型"), status["models"]["video"])
            if st.form_submit_button(tr("Save models", "保存模型配置")):
                manager.update({"GEMINI_MODEL": text_model, "GEMINI_VIDEO_MODEL": video_model, "DEEPSEEK_MODEL": deepseek_model})
                st.rerun()
        tested = st.selectbox(tr("Connection to test", "要测试的连接"), ("all", *KEY_NAMES),
                              format_func=lambda key: PROVIDERS.get(key, tr("All configured services", "所有已配置服务")))
        if st.button(tr("Run live connection test", "测试真实连接")):
            st.json(manager.test(tested))
    except (ValueError, OSError, SubprocessError):
        st.error(tr("Could not update or test the local configuration.", "无法更新或测试本地配置。"))


def integrations(manager, tr, output_dir=None):
    st.subheader(tr("Upstream · Send a request", "上游 · 提交检索请求"))
    st.write(tr(
        "Send a JSON request by CLI, call the Python package, or use the MCP run_research tool.",
        "上游工具可以用 CLI 提交 JSON，调用 Python 包，或通过 MCP 使用 run_research 工具。",
    ))
    st.code("x2-research run INPUT/request.json --mock --json", language="powershell")
    st.download_button(tr("Download request schema", "下载输入 Schema"),
                       json.dumps(REQUEST.json_schema(), ensure_ascii=False, indent=2),
                       file_name="research_request.schema.json", mime="application/json", on_click="ignore")
    for request, name in ((BusinessRequest(only_new=True), "business_template.json"),
                          (ContentRequest(only_new=True), "content_template.json")):
        st.download_button(f"{tr('Download', '下载')} {name}", request.model_dump_json(indent=2),
                           file_name=name, mime="application/json", on_click="ignore")

    st.subheader(tr("Downstream · Read a task bundle", "下游 · 读取任务结果"))
    st.write(tr(
        "Email Marketing reads dealers.json. Video Production reads content.json and briefs.json. "
        "Open Results and Exports to download the files for a job.",
        "邮件营销读取 dealers.json。视频制作读取 content.json 和 briefs.json。"
        "在「结果与导出」选中任务，就能下载对应文件和 manifest.json。",
    ))
    if output_dir is None:
        st.code(str(manager.settings().output_dir), language=None)
    schemas = {"manifest": Manifest, "dealers": DealerResult, "content": ContentResult, "briefs": BriefResult}
    selected = st.selectbox(tr("Output schema", "输出 Schema"), tuple(schemas))
    st.download_button(tr("Download selected output schema", "下载所选输出 Schema"),
                       json.dumps(schemas[selected].model_json_schema(), indent=2),
                       file_name=f"{selected}.schema.json", mime="application/json", on_click="ignore")
    guide = app_root() / "INTERFACE.md"
    if guide.is_file():
        st.download_button(tr("Download integration guide", "下载对接指南"), guide.read_bytes(),
                           file_name=guide.name, mime="text/markdown", on_click="ignore")
    else:
        st.caption(tr("INTERFACE.md is included in the full distribution ZIP.", "完整分发 ZIP 中包含 INTERFACE.md。"))


def localized_progress(message, chinese):
    if event := retrieval_event(message):
        return event[1][int(chinese)]
    if chinese:
        if message.startswith("Model task: "):
            for english, translation in (
                ("extract directory listings", "按地区提取商家名单"),
                ("choose distinct supported findings", "按问题筛选有证据的结论"),
                ("derive a worked example", "根据规则推导示例"),
                ("check claims against matching quotes", "逐项核对说法与引文"),
                ("plan public queries based on remaining gaps", "规划检索方向"),
                ("compare page evidence and propose follow-up queries", "查找网页证据和未解决的问题"),
                ("check each business against its own website", "逐家查找商家官网与证据"),
                ("verify company identity and local sales evidence", "核验企业身份、本地经营与销售证据"),
                ("classify video title and description relevance", "判断视频标题和简介的主题相关性"),
                ("verify web relevance, publication date and summarize", "核验网页主题、发布日期并归纳摘要"),
                ("analyze video visuals and audio", "分析视频画面和声音"),
            ):
                message = message.replace(english, translation)
        if message.startswith("Candidate decision: "):
            parts = message.removeprefix("Candidate decision: ").split(" | ", 3)
            if len(parts) == 4:
                outcome, reason, label, target = parts
                status = CANDIDATE_OUTCOMES.get(outcome, (outcome, outcome))[1]
                detail = CANDIDATE_REASONS.get(reason, (reason, reason))[1]
                return f"候选判定 · {status} · {detail} · {label} · {target}"
        for text, translated in PROGRESS.items():
            if message.startswith(text):
                message = translated + message[len(text):]
                break
    return message


def show_research_scope(data, settings, mock, tr):
    scope = tr("Offline demo", "模拟模式") if mock else tr("Live search", "实查模式")
    discovery = tr("new results only", "只返回新发现") if data["only_new"] else tr(
        "include previously seen results", "允许返回已见结果")
    limit = data["limit"]
    st.text(tr(f"{scope} · Up to {limit} results · {discovery}", f"{scope} · 本轮最多返回 {limit} 条 · {discovery}"))
    if data["task_type"] == "business":
        country, industry = data["country"], settings.redact(data["industry"])
        kind = tr(*BUSINESS_TYPES[data["business_type"]])
        st.text(tr(f"Market {country} · Industry {industry} · {kind}", f"市场 {country} · 行业 {industry} · {kind}"))
        if not data["only_new"] and not mock:
            st.caption(tr("Matching verified records are reused first. The engine searches for more if needed.",
                          "优先复用符合条件的历史记录，数量不够时再联网补查。"))
    else:
        topic, days, analyze_top = settings.redact(data["topic"]), data["days"], data["analyze_top"]
        platform, kind = tr(*PLATFORMS[data["platform"]]), tr(*CONTENT_TYPES[data["content_type"]])
        st.text(tr(
            f"Topic {topic} · {platform} · {kind} · Last {days} days · Analyze up to {analyze_top} videos",
            f"主题 {topic} · {platform} · {kind} · 最近 {days} 天 · 最多分析 {analyze_top} 个视频",
        ))
    if not mock and (data["task_type"] == "business" or data["platform"] in ("web", "all")):
        st.caption(tr(
            f"Up to {limit * 3} website candidates can enter review this run.",
            f"本轮最多安排 {limit * 3} 个网站候选进入核验。",
        ))
    if not mock:
        st.caption(tr(f"Text analysis · {settings.text_provider}/{settings.text_model}",
                      f"文本分析 · {settings.text_provider}/{settings.text_model}"))


def show_research_summary(result, elapsed, tr):
    count, limit = len(result.items), result.stats["requested_count"]
    st.write(tr(f"Kept {count} of up to {limit} results in {elapsed:.1f}s.",
                f"本轮保留 {count} 条，上限 {limit} 条，耗时 {elapsed:.1f} 秒。"))
    if reused := result.stats.get("reused_dealers"):
        st.write(tr(f"Reused {reused} records from history.", f"其中 {reused} 条直接复用历史记录。"))
    if "skipped_seen" in result.stats:
        skipped = result.stats["skipped_seen"]
        st.write(tr(f"Skipped {skipped} unique previously seen candidates.", f"跳过 {skipped} 个历史已见候选。"))
    if result.stats.get("discovery_outcome") == "no_new_results":
        st.write(tr("The search finished with no new matches.", "本轮已完成核验，没有找到符合条件的新增记录。"))
    if "video_analyzed" in result.stats:
        analyzed, metadata = result.stats["video_analyzed"], result.stats["metadata_only"]
        st.write(tr(f"Video briefs: {analyzed} based on media, {metadata} based on metadata only.",
                    f"视频分析：{analyzed} 条基于实际画面，{metadata} 条仅基于标题和简介。"))
    if attempts := result.stats.get("provider_attempts"):
        counts = " · ".join(f"{PROVIDERS.get(name, name)} {number}" for name, number in attempts.items())
        st.caption(tr(f"API requests including retries · {counts}", f"API 请求次数（含重试）· {counts}"))
    for error in result.errors:
        message = tr(error.message, ERRORS.get(error.code, error.message))
        st.warning(f"{PROVIDERS.get(error.provider, error.provider) or tr('Research', '检索')} · {message}")


def show_search_contributions(stats, tr):
    show_usage(stats, tr)
    if "agent_rounds" in stats:
        st.info(tr("Agent rounds / stop reason", "实际检索轮数 / 停止原因") +
                f" · {stats['agent_rounds']} / {stats['agent_stop']}")
    if "search_hits" not in stats:
        return
    st.markdown(tr("**Web search contributions**", "**网页搜索服务贡献**"))
    st.caption(tr("A source may be found by multiple services. Counts include only actual returned candidates.",
                  "同一来源可能由多个服务发现，以下统计来自实际返回的候选。"))
    st.dataframe([
        {tr("Service", "服务"): PROVIDERS[name], tr("Returned hits", "返回次数"): stats["search_hits"][name],
         tr("Unique candidate URLs", "去重候选链接"): stats["search_candidates"].get(name, 0),
         tr("Retained results", "最终收录贡献"): stats["search_retained"].get(name, 0)}
        for name in stats["search_hits"]
    ], hide_index=True)


def show_candidate_table(events, tr, result=None):
    labels = (tr("Candidate", "候选"), tr("Status", "状态"), tr("Reason", "原因"))
    rows = []
    counts = Counter()
    capped = 0
    for event in events.values():
        outcome, reason = event.outcome, event.reason
        if result is not None and outcome in ("found", "checking"):
            outcome = "pending"
            reason = "result_limit" if len(result.items) >= result.stats["requested_count"] else "unfinished"
        detail = tr(*CANDIDATE_REASONS.get(reason, ("", "")))
        if reason == "candidate_limit":
            capped += 1
            if event.rank is not None and event.review_limit is not None:
                detail = tr(f"Queue position {event.rank}. Only the first {event.review_limit} candidates were selected for review.",
                            f"排在第 {event.rank} 位，本轮只安排前 {event.review_limit} 个候选核验。")
        elif outcome == "pending" and reason == "result_limit":
            detail = tr("The result limit was reached before this candidate was reviewed.",
                        "已达到本轮返回上限，这条候选还没有核验。")
        elif outcome == "excluded" and reason in ("business_evidence", "relevance"):
            detail = (tr("Insufficient evidence for the target market and product sales", "缺少目标市场或销售证据")
                      if reason == "business_evidence" else tr("Topic match could not be confirmed", "未通过主题相关性筛选"))
        elif outcome == "unavailable" and reason == "video_details":
            detail = tr("YouTube did not return video details", "YouTube 未返回视频详情")
        if reason == "queued_for_next_run":
            counts["queued"] += 1
            status = tr("Verified and queued", "已核验，待收录")
        else:
            counts[outcome] += 1
            status = tr(*CANDIDATE_OUTCOMES[outcome])
        rows.append(dict(zip(labels, (event.label, status, detail))))
    if rows:
        kept, excluded, unavailable, pending = (counts[key] for key in ("kept", "excluded", "unavailable", "pending"))
        st.caption(tr(
            f"Candidates seen {len(rows)} · Kept {kept} · Excluded {excluded} · Not checked {pending} · Could not verify {unavailable}",
            f"已看到 {len(rows)} 个候选 · 保留 {kept} · 排除 {excluded} · 未核验 {pending} · 未能核验 {unavailable}",
        ))
        if queued := counts["queued"]:
            st.caption(tr(f"Verified and queued for a later batch: {queued}", f"已核验、待下一轮收录：{queued} 条"))
        if capped:
            st.caption(tr(
                "Queue position indicates review order. Increase the per-run result limit to review more candidates.",
                "这里的顺序是核验顺序。想让更多候选进入核验，可以调高「每次最多返回几条」。",
            ))
        st.dataframe(rows, hide_index=True, height=min(300, 40 + 34 * len(rows)), column_config={
            labels[2]: st.column_config.TextColumn(labels[2], width="large"),
        })


def show_search_services(settings, tr):
    st.subheader(tr("Web search services", "网页搜索服务"))
    descriptions = {
        "tavily": ("Search and extract original webpages", "网页搜索、原文提取"),
        "exa": ("Semantic search · API key", "语义搜索 · API Key"),
        "searxng": ("Aggregated search · instance URL", "聚合搜索 · 实例地址"),
        "brave": ("Independent web index · API key", "独立网页索引 · API Key"),
        "vane": ("AI search citations · instance URL", "AI 检索引用 · 实例地址"),
    }
    for column, (name, description) in zip(st.columns(len(descriptions)), descriptions.items()):
        with column.container(border=True):
            st.markdown(f"**{PROVIDERS[name]}**")
            if settings.keys.get(name):
                st.success(tr("Configured · called during web search", "已配置 · 网页实查时调用"))
            else:
                st.warning(tr("Missing configuration", "待配置 · 暂未调用"))
            st.caption(tr(*description))
    st.caption(tr(f"Text analysis model · {PROVIDERS[settings.text_provider]} / {settings.text_model}. "
                  "Gemini is used for direct video analysis when available.",
                  f"文本分析模型 · {PROVIDERS[settings.text_provider]} / {settings.text_model}。直接视频分析使用 Gemini（已配置时）。"))


def show_running_job(job, settings, tr):
    entries, events = job.snapshot()
    phase, label = 0, ("Preparing", "准备检索")
    for entry in entries:
        for value, prefixes, title in PROGRESS_PHASES:
            if value > phase and entry.action.startswith(prefixes):
                phase, label = value, title
    st.progress(phase, text=tr("Background search", "后台检索") + " · " + tr(*label))
    st.caption(tr("You can switch sections while this search runs.", "可切换到其他功能，当前任务会继续运行。"))
    with st.expander(tr("Search scope and candidates", "查看检索范围和候选")):
        show_research_scope(job.request, settings, False, tr)
        if events:
            show_candidate_table(events, tr)


def run_form(section, manager, tr, chinese, *, live_only=False, output_dir=None, archive=None):
    from .web_search import conversation

    current = web_jobs.jobs().get(section)
    if section == "business":
        web_layout.hero(tr("Which dealers are you looking for?", "想找什么样的经销商？"),
                        tr("Choose a market and industry. Check sales evidence and public contacts.",
                           "选择地区和行业，查找销售证据、官网和商务联系方式。"), compact=bool(current))
    else:
        web_layout.hero(tr("What topic are you exploring?", "想搜集哪方面的内容？"),
                        tr("Choose a platform and date range to find recent videos, articles or discussions.",
                           "按平台和时间查找视频、文章或讨论帖。"), compact=bool(current))
    local = st.get_option("server.address") in LOCAL_ADDRESSES
    try:
        settings = manager.settings()
    except ValueError:
        st.error(tr("Review the local configuration in API Configuration.", "请在「API 密钥配置」核对运行配置。"))
        return
    keys = settings.keys
    web_available = bool((keys["tavily"] or keys["exa"]) and keys[settings.text_provider])
    youtube_available = bool(keys["youtube"])
    live_available = web_available if section == "business" else web_available or youtube_available
    live_default = local and (web_available if section == "business" else youtube_available and bool(keys[settings.text_provider]))
    if live_only and not live_available:
        st.info(tr(
            "Live research is unavailable until this deployment's API keys are configured.",
            "云端 API Key 尚未配齐，暂时无法开始实查。",
        ))
        return
    if not live_available:
        st.info(tr(
            "This instance is ready for sample data. To run a live search, configure its API keys.",
            "此页面可检索演示数据。实查需要为当前运行环境配置 API Key。",
        ))
    modes = ("live",) if live_only else ("mock", "live") if live_available else ("mock",)
    if archive:
        st.caption(tr("Live searches and their results appear in the public archive.", "实查任务和结果会显示在公开档案中。"))
    composer = (st.expander(tr("Adjust search and run again", "调整条件，重新检索"))
                if current and not current.error else st.container())
    with composer:
        submitted = research_form(section, tr, chinese, modes=modes, live_default=live_default and not live_only,
                                  default_platform="web" if web_available and not youtube_available else "youtube")
    if not current:
        with st.expander(tr("Search services and model", "查看搜索服务与模型")):
            show_search_services(settings, tr)
    storage_key = f"last-{section}"
    trace_key = f"trace-{section}"
    request_key = f"request-{section}"
    retry_key = "continue-content-queue" if section == "content" else "retry-with-history-business"
    archive_notice_key = f"archive-notice-{section}"
    previous = st.session_state.get(storage_key)
    if st.session_state.pop(retry_key, False) and (prior := st.session_state.get(request_key)):
        if section == "content" and previous and (queued := previous.stats.get("queued_content")):
            submitted = ({**prior, "only_new": True, "limit": min(prior["limit"], queued)}, False)
        elif section == "business":
            submitted = ({**prior, "only_new": False}, False)
    if submitted:
        data, mock = submitted
        web_jobs.submit(section, data, settings, run_research, mock=mock, output_dir=output_dir, archive=archive)
    job = web_jobs.jobs().get(section)
    if job:
        req = job.request
        if section == "business":
            country = req["country"].upper().strip()
            market = market_label(country, chinese) if country in MARKETS else country
            query = " · ".join([market, req["industry"], tr(*BUSINESS_TYPES[req["business_type"]])])
            if req.get("agent"):
                query = req["agent"]["goal"] + "\n" + query
        else:
            days = req["days"]
            query = " · ".join([req["topic"], tr(*PLATFORMS[req["platform"]]),
                                tr(f"Last {days} days", f"最近 {days} 天")])
        if job.error:
            conversation(query, tr("Search failed", "检索未完成"))
            web_jobs.show_error(job, tr)
            return False
        if web_jobs.pending(section):
            conversation(query, tr("Searching", "正在检索"))
            st.fragment(run_every=1)(show_running_job)(job, settings, tr)
            return False
        count = len(job.result.items)
        elapsed = job.finished - job.started
        summary = tr(f"{count} results · {elapsed:.1f}s", f"收录 {count} 条 · 用时 {elapsed:.1f} 秒")
        status = tr(*STATUSES[job.result.status])
        if not count and job.result.status == "success":
            status = tr("No new matches", "未找到新匹配")
        conversation(query, status + " · " + summary)

    with st.container():
        result = st.session_state.get(storage_key)
        if result is not None and (not live_only or not result.is_mock):
            notice = st.session_state.get(archive_notice_key)
            if notice == "saved":
                st.caption(tr("Saved to the public research archive.", "本轮可长期保存的结果已写入公开档案。"))
            elif notice == "failed":
                st.warning(tr("Could not sync the archive yet. The current results are available to download.",
                              "云档案暂未同步，本轮结果仍可下载。"))
            with st.expander(tr("Search details and logs", "检索范围、候选与运行记录")) as details:
                if job and job.result is result:
                    show_research_scope(job.request, settings, result.is_mock, tr)
                    show_research_summary(result, job.finished - job.started, tr)
                if events := st.session_state.get(trace_key):
                    show_candidate_table(events, tr, result)
                show_timeline(result._trace, tr, lambda message: localized_progress(message, chinese))
                show_workflow(section, tr, mock=result.is_mock, text_provider=settings.text_provider)
                show_search_services(settings, tr)
            if result.output_dir and result._manifest:
                display_result(Path(result.output_dir), result._manifest, result.stats, tr, details=details)
                if section == "content" and result.stats.get("queued_content"):
                    st.button(tr("Continue with saved results", "继续收录已核验结果"),
                              key=f"continue-content-{result.job_id}",
                              on_click=st.session_state.__setitem__, args=(retry_key, True))
                if section == "business" and not result.is_mock and result.stats.get("discovery_outcome") == "no_new_results":
                    def include_history():
                        st.session_state[retry_key] = True
                        st.session_state["business-only-new"] = False

                    st.button(tr("Search again including previously found businesses", "包含历史结果，用同样条件再查"),
                              key=f"include-history-{result.job_id}", on_click=include_history)
            else:
                for error in result.errors:
                    st.error(tr(error.message, ERRORS.get(error.code, error.message)))
    return bool(submitted and result and result.output_dir and result._manifest and not result.is_mock)


@st.fragment
def research_register(manager, tr, output_dir, archive):
    from .web_records import audit_records, search_records

    def save_record_type():
        st.query_params["records"] = st.session_state["register-record-type"]

    record_types = {"business": tr("Dealers", "经销商"), "content": tr("Content", "内容"),
                    "search": tr("Web Q&A", "联网问答"), "audit": tr("Verification", "联网核验")}
    choice = st.query_params.get("records", "business")
    default_type = tuple(record_types).index(choice) if choice in record_types else 0
    record_type = st.radio(tr("Record type", "记录类别"), tuple(record_types), index=default_type,
                           horizontal=True, width="stretch", key="register-record-type", format_func=record_types.__getitem__,
                           on_change=save_record_type, label_visibility="collapsed", persist_state="session")
    try:
        number_root = output_dir or manager.settings().output_dir
    except ValueError:
        st.info(tr("Set a valid output directory in API Configuration to view saved records.",
                   "请在「API 密钥配置」核对输出目录，才能查看累计记录。"))
        return
    roots = (number_root,)
    if archive:
        roots = (*roots, archive.output_dir)
    if record_type in ("business", "content"):
        (display_dealer_book if record_type == "business" else display_content_book)(roots, tr, number_root)
    elif record_type == "search":
        search_records(st.session_state.get("private-record-root"), tr)
    else:
        audit_records(st.session_state.get("private-record-root"), tr)


def research_workspace(manager, tr, chinese, live_only, output_dir, archive):
    local = st.get_option("server.address") in LOCAL_ADDRESSES
    start = st.query_params.get("mode") or ("records" if "records" in st.query_params else None)
    section = web_layout.navigation(tr, SECTIONS, start)
    previous = st.session_state.get("last-page")
    st.session_state["last-page"] = section
    if section == "records":
        if previous in ("business", "content", "search", "audit"):
            st.session_state["register-record-type"] = previous
            st.query_params["records"] = previous
        hint = tr("Only this session. Download records to keep a copy.", "仅显示本次访客会话的记录。需要留存时请下载。") if live_only and not archive else tr(
            "Choose a category to browse history.", "按类别查看历史结果，筛选条件分别保留。")
        web_layout.hero(tr(*SECTIONS[section]), hint, compact=True)
        research_register(manager, tr, output_dir, archive)
        return
    if section not in ("search", "business", "content"):
        web_layout.hero(tr(*SECTIONS[section]), tr("Choose a result and check its sources.", "选择检索任务，核对证据或与 GPT 做同题对比。")
                        if section == "audit" else "", compact=True)
    if section == "audit":
        from .web_audit import live_workspace
        live_workspace(st.session_state.get("private-record-root"))
    elif section == "search":
        from .web_search import panel
        panel(manager, tr, live_only or local, st.session_state.get("private-record-root") or output_dir)
    elif live_only and section in ("config", "check"):
        from .web_link import cloud_services, personal_settings
        cloud_services(manager.settings(), tr)
        if section == "config":
            personal_settings(tr)
    elif section == "config":
        configuration(manager, tr)
    elif section == "check":
        st.json(manager.status())
        st.caption(tr("Live connection tests are available in API Configuration.",
                      "在「API 密钥配置」里可以测试真实连接。"))
    elif section == "integrations":
        integrations(manager, tr, output_dir)
    elif section == "results":
        records = manifests(output_dir or manager.settings().output_dir)
        if local or live_only:
            records = [(directory, m) for directory, m in records if not m.is_mock]
        if archive:
            by_job = {manifest.job_id: (directory, manifest) for directory, manifest in manifests(archive.output_dir)}
            for directory, manifest in records:
                by_job[manifest.job_id] = (directory, manifest)
            records = list(by_job.values())
            records.sort(key=result_timestamp, reverse=True)
        if not records:
            st.info(tr("Run a research task to create an output bundle.", "先运行一次检索，结果会出现在这里。"))
            return
        directory, manifest = st.selectbox(
            tr("Job", "任务"), records,
            format_func=lambda pair: f"{tr(*SECTIONS[pair[1].task_type])} · "
            f"{tr(*STATUSES[pair[1].status])} · {pair[1].job_id}",
        )
        item_file = "dealers.json" if manifest.task_type == "business" else "content.json"
        stats = json.loads(artifact(directory, manifest.files[item_file]).read_text(encoding="utf-8"))["stats"]
        display_result(directory, manifest, stats, tr)
        show_workflow(manifest.task_type, tr, mock=manifest.is_mock, text_provider=stats.get("text_provider"))
        show_timeline(read_trace(directory, manifest), tr, lambda message: localized_progress(message, chinese))
    else:
        if run_form(section, manager, tr, chinese, live_only=live_only or local, output_dir=output_dir, archive=archive):
            st.rerun()


def main():
    st.set_page_config(page_title="X2 Research Engine C", layout="wide", initial_sidebar_state="auto")
    st.html("""<style>
        .st-key-research-terminal {background-color: #142033; border-radius: 0.5rem;}
        .st-key-research-terminal [data-testid="stText"] {font-size: 0.82rem;}
        .st-key-research-terminal [data-testid="stText"],
        .st-key-research-terminal [data-testid="stText"] * {color: #f5f9ff !important;}
        .st-key-research-terminal [data-testid="stText"] pre {white-space: pre-wrap; overflow-wrap: anywhere;}
    </style>""")
    from . import desktop_link
    from .web_link import desktop_page, visitor_choice
    if st.query_params.get("mode") == "pc-connector" and desktop_link.configured():
        desktop_page()
        return
    web_layout.setup()
    chinese = st.session_state.get("ui-language", "简体中文") == "简体中文"

    def tr(en, zh):
        return zh if chinese else en

    manager = ConfigManager()
    live_only = os.environ.get("X2_STREAMLIT_LIVE_ONLY") == "1"
    output_dir = None
    archive = None
    if live_only:
        root = manager.settings().output_dir
        repository = os.environ.get("X2_DEALER_ARCHIVE_REPO")
        key = os.environ.get("X2_DEALER_ARCHIVE_SSH_KEY")
        if repository and key:
            output_dir = root / "public-research"
            archive = DealerArchive(root / "research-archive", repository, key)
            try:
                archive.open()
            except (ArchiveError, OSError):
                st.warning(tr("The archive is offline. This instance still shares results with all visitors.",
                              "云历史档案暂时无法读取。本实例仍会向所有访客共享检索结果。"))
                archive = None
            if st.query_params.get("import-recent-content") == "1":
                uploaded = st.file_uploader(tr("Signed recent content transfer", "近期内容迁移包"), type="json")
                if uploaded and st.button(tr("Import signed research", "导入已签名记录")):
                    try:
                        imported = import_recent_content(uploaded.getvalue(), output_dir, key)
                        st.success(tr(f"Imported {imported} jobs.", f"已导入 {imported} 个任务。"))
                    except (KeyError, OSError, ValueError):
                        st.error(tr("The research transfer could not be imported.", "无法导入该迁移包。"))
        else:
            # Keep private session bundles outside the tree synchronized by a shared archive.
            session_id = st.session_state.setdefault("cloud-session-id", uuid4().hex)
            output_dir = root / "sessions" / session_id
    # Shared dealer archives must never contain private Q&A or audit reports.
    if live_only:
        private = root / "sessions" / st.session_state.setdefault("cloud-session-id", uuid4().hex)
    else:
        private = manager.settings().output_dir if st.get_option("server.address") in LOCAL_ADDRESSES else None
    st.session_state["private-record-root"] = private
    web_jobs.collect()
    web_jobs.terminal(tr, SECTIONS, STATUSES, lambda message: localized_progress(message, chinese))
    from . import session_keys
    from .web_link import search_profile, mode_picker
    mode, api_key = search_profile(tr, live_only)
    with session_keys.activate(st.session_state.get("visitor-keys")), session_keys.profile(
            mode, api_key), desktop_link.access(live_only and bool(st.session_state.get("pc-search-consent"))):
        research_workspace(manager, tr, chinese, live_only, output_dir, archive)
    mode_picker(tr, mode, api_key, live_only)
    if live_only:
        visitor_choice(tr)
    st.sidebar.divider()
    st.sidebar.radio("语言 / Language", ("简体中文", "English"), key="ui-language", horizontal=True,
                     label_visibility="collapsed")
