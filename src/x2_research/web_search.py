"""Conversation and source review for the general web search workflow."""
from html import escape
import re

import streamlit as st
from pydantic import ValidationError

from . import web_jobs
from .core.clean import domain, normalize_url
from .engine import run_research
from .schemas import SearchRequest
from .web_flow import STOP
from .web_trace import show_usage


def conversation(question, subtitle):
    """Shared, plain-text user bubble and response header for research pages."""
    st.html(f"""
    <div style="max-width:84%;width:fit-content;margin:6px 0 18px auto;
                background:#f1f0ff;color:#30286f;border-radius:17px 17px 4px 17px;
                padding:12px 17px;white-space:pre-wrap;overflow-wrap:anywhere">{escape(question)}</div>
    <div style="display:flex;gap:10px;align-items:center;font-size:14px;font-weight:600">
        <span style="flex:none;display:grid;place-items:center;width:28px;height:28px;
                     background:#584bdd;color:white;font-size:12px;border-radius:50%">X2</span>
        {escape(subtitle)}
    </div>""")


def _remember(live_only):
    """Collect the latest answer even when it finished on another page."""
    state = st.session_state
    turns = state.setdefault("qa-turns", {})
    result = state.get("search-answer")
    if result and (not live_only or not result.is_mock) and result.job_id not in turns:
        question = state.get("answered-question", "")
        submitted = state.get("submitted-search", {})
        turns[result.job_id] = dict(result=result, question=question, settings=submitted,
                                    prompt=submitted.get("question", question),
                                    context=submitted.get("context", ()))
        if len(turns) > 20:
            del turns[next(iter(turns))]
        state["qa-view"] = result.job_id
        state["qa-parent"] = None
        state["question"] = turns[result.job_id]["prompt"]
    return turns


def _open_turn(turn_id=None, *, follow=False, prompt=""):
    state = st.session_state
    state["qa-view"] = None if follow else turn_id
    state["qa-parent"] = turn_id if follow else None
    if turn_id:
        for key, value in state["qa-turns"][turn_id]["settings"].items():
            if key.startswith("search-"):
                state[key] = value
    if job := web_jobs.jobs().get("search"):
        state["qa-dismissed"] = job.started
    state["question"] = state["qa-turns"][turn_id]["prompt"] if turn_id and not follow else prompt


def _question(prompt, context, tr):
    """Put the current request first. Do not feed earlier answers back as facts."""
    if not context:
        return prompt
    prefix = tr("Earlier questions for context only. Research the current question independently.",
                "以下是此前的问题，仅用于理解指代。请独立联网查证本轮问题。")
    return prompt + "\n\n" + prefix + "\n" + "\n".join(context)


def _compose(settings, tr, live_only, output_dir, context):
    state = st.session_state
    saved = state.get("submitted-search", {})
    busy = web_jobs.pending("search")
    # A Streamlit form discards unsent edits on navigation. Commit drafts on
    # the next widget action and submit work only from the explicit button.
    field = dict(persist_state="session", on_change="ignore")
    with st.container(key="x2-task-composer", border=True):
        prompt = st.text_area(tr("Question", "想查什么？"), **field, max_chars=1500, key="question",
                              label_visibility="collapsed", height=96, disabled=busy,
                              placeholder=tr("What else should I check?", "接着问，例如还有哪些商家在美国本地发货？")
                              if context else tr("Ask a question or describe the information you need…",
                                                "输入问题，或描述你想查找的信息…"))
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            with st.popover(tr("Settings", "搜索设置"), icon=":material/tune:"):
                left, right = st.columns(2)
                rounds = left.number_input(tr("Max rounds", "最多轮数"), 1, 4,
                                           saved.get("search-rounds", 3), key="search-rounds", **field)
                calls = right.number_input(tr("Request limit", "请求次数上限"), 1, 150,
                                           saved.get("search-calls", 45), key="search-calls", **field)
                allow = st.text_input(tr("Only these domains", "只引用这些域名"), saved.get("search-allow", ""),
                                      placeholder="example.org, docs.example.org", key="search-allow", **field)
                block = st.text_input(tr("Exclude domains", "排除这些域名"), saved.get("search-block", ""),
                                      placeholder="example.net", key="search-block", **field)
                vane = st.checkbox(tr("Include Vane", "额外调用 Vane"),
                                   value=bool(settings.keys.get("vane") and saved.get("search-vane")),
                                   disabled=not settings.keys.get("vane") or settings.search_mode == "economy", key="search-vane", **field)
            if not live_only:
                ready = _ready(settings)
                mock = st.checkbox(tr("Offline example", "离线示例"),
                                   value=not ready or saved.get("search-mock", False),
                                   disabled=not ready, key="search-mock", **field)
            else:
                mock = False
            st.space("stretch")
            submit = st.button(tr("Search", "联网查询"), type="primary", disabled=busy,
                               icon=":material/arrow_upward:", icon_position="right",
                               help=tr("Sends the question to search providers and uses API quota.",
                                       "提交后将问题发给检索服务并消耗 API 额度。"))
    if not submit or busy:
        return

    def hosts(value):
        return [s.strip() for s in value.replace("，", ",").split(",") if s.strip()]

    prompt = settings.redact(prompt.strip())
    if not prompt:
        st.warning(tr("Enter a question.", "请先输入问题。"))
        return
    question = _question(prompt, context, tr)
    if len(question) > 1500:
        st.warning(tr("The questions exceed 1,500 characters. Shorten this follow-up or start a new question.",
                      "问题连同前文超过 1500 字，请缩短追问或新建问答。"))
        return
    try:
        req = SearchRequest(question=question, rounds=rounds, max_calls=calls,
                            use_vane=bool(vane and settings.keys.get("vane") and settings.search_mode != "economy"),
                            allowed_domains=hosts(allow), blocked_domains=hosts(block))
    except ValidationError:
        st.warning(tr("Enter plain domain names, e.g. docs.python.org.", "域名只填主机名，例如 docs.python.org。"))
        return
    state["submitted-search"] = settings.redact({
        "question": prompt, "search-rounds": rounds, "search-calls": calls,
        "search-allow": allow, "search-block": block, "search-vane": vane, "search-mock": mock,
    })
    state["submitted-search"]["context"] = context
    state["qa-view"] = None
    web_jobs.submit("search", req.model_dump(), settings, run_research, mock=mock, output_dir=output_dir)
    # Very short jobs can finish before the worker triggers its own rerun.
    st.rerun()


def _linked_findings(result):
    """Format original text safely. Only host-assigned citation IDs produce links."""
    paragraphs = []
    for item in result.items:
        body = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", escape(item.text))
        links = []
        for n in dict.fromkeys(c.page for c in item.citations):
            if 1 <= n <= len(result.sources):
                source = result.sources[n-1]
                if url := normalize_url(source.url):
                    links.append(f'<a href="{escape(url)}" title="{escape(source.title or url)}" '
                                 f'target="_blank" rel="noopener noreferrer">[{n}]</a>')
        if result.stats.get("distinct_businesses") and item.citations:
            page = item.citations[0].page
            if 1 <= page <= len(result.sources):
                url = normalize_url(result.sources[page-1].url)
                if url:
                    body += (f' · <a href="{escape(url)}" target="_blank" rel="noopener noreferrer">'
                             f'{escape(domain(url))}</a>')
        paragraphs.append(f'<p>{body} {" ".join(links)}</p>')
    return '<div class="x2-answer">' + "".join(paragraphs) + '</div>'


def _answer(turn, job, tr):
    result = turn["result"]
    if turn["context"]:
        with st.expander(tr("Earlier questions", "关联问题")):
            for question in turn["context"]:
                st.text(question)
    count = len(result.sources)
    subtitle = tr(f"Read {count} pages", f"已读取 {count} 个网页")
    if result.status == "partial":
        subtitle += tr(" · Partial answer", " · 部分结果")
    if "questions_total" in result.stats:
        offered = result.stats["questions_answered"]
        total = result.stats["questions_total"]
        subtitle += tr(f" · Answered {offered}/{total} questions", f" · 已答 {offered}/{total} 问")
    if "distinct_businesses" in result.stats:
        found = result.stats["distinct_businesses"]
        goal = result.stats.get("requested_businesses")
        amount = f"{found}/{goal}" if goal else str(found)
        subtitle += tr(f" · {amount} distinct businesses", f" · 去重后 {amount} 家")
    if result.is_mock:
        subtitle = tr("Offline example", "离线示例，未联网")
    conversation(turn["prompt"], subtitle)
    if result.stats.get("intent") == "directory" and result.items:
        st.caption(tr("Directory leads only. Check current sales and authorization separately.",
                      "目录候选名单 · 收录不代表已核实在营或品牌授权。"))
        link = tr("Source", "原文")
        rows = []
        for item in result.items:
            pages = list(dict.fromkeys(c.page for c in item.citations if 1 <= c.page <= count))
            rows.append({tr("Business", "商家"): item.text,
                         link: result.sources[pages[0]-1].url if pages else None,
                         tr("References", "出处编号"): " ".join(f"[{n}]" for n in pages)})
        st.dataframe(rows, hide_index=True, width="stretch",
                     column_config={link: st.column_config.LinkColumn(display_text=tr("Open", "打开原文"))})
    elif result.answer:
        with st.container(key="qa-reply"):
            if result.items and result.stats.get("pipeline") in ("evidence-v2", "evidence-v3"):
                st.html(_linked_findings(result))
            else:
                st.text(result.answer)
    else:
        st.info(tr("Insufficient evidence for an answer.", "未取得足够证据，暂时无法作答。"))
    if result.gaps:
        with st.expander(tr(f"Unresolved · {len(result.gaps)}", f"尚未核实 · {len(result.gaps)}")):
            for gap in result.gaps:
                st.text(gap)
    if any(error.code == "usage_limit" for error in result.errors):
        st.caption(tr("Tavily refused the request (432). Check workspace or quota limits.",
                      "Tavily 受限（432），本轮已跳过该服务。请检查工作区或用量限制。"))
    if result.stats.get("searxng_status"):
        st.caption(tr("SearXNG was unavailable. Other sources continued.", "SearXNG 暂不可用，已继续检索其他来源。"))
    with st.container(horizontal=True, vertical_alignment="center"):
        if result.answer:
            st.button(tr("Follow up", "继续追问"), type="primary", icon=":material/reply:",
                      on_click=_open_turn, args=(result.job_id,), kwargs={"follow": True})
        if count:
            with st.popover(tr("Sources", "查看来源"), icon=":material/link:"):
                for i, source in enumerate(result.sources, 1):
                    st.link_button(f"[{i}] {source.title or source.url}", source.url, key=f"source-{result.job_id}-{i}")
                    st.caption(f"{source.reader} · {', '.join(source.discovered_by)}")
                    for quote in dict.fromkeys(c.quote for f in result.items for c in f.citations if c.page == i):
                        st.text(quote)
        with st.popover(tr("Run details", "运行详情"), icon=":material/receipt_long:"):
            if reason := STOP.get(result.stats.get("stop")):
                st.markdown("**" + tr(*reason) + "**")
            show_usage(result.stats, tr)
            st.text(turn["question"])
            for error in result.errors:
                st.warning(error.message)
            st.json(result.stats, expanded=False)
            if job and job.result is result:
                entries, _ = job.snapshot()
                st.json([e.model_dump() for e in entries], expanded=False)
            st.download_button(tr("Download JSON", "下载问答 JSON"), result.model_dump_json(indent=2),
                               "answer.json", "application/json", on_click="ignore")
    if result.answer and not result.is_mock:
        from .web_audit import panel as audit_panel
        audit_panel(result.model_dump(mode="json"), turn["question"], live=True)


def _examples(tr):
    examples = (
        ("storefront", tr("Find dealers", "寻找经销商"),
         tr("Find US FPV dealers and include official stores and proof of local sales.",
            "收集美国 FPV 经销商，列出官网与本地销售证据。")),
        ("compare_arrows", tr("Compare concepts", "对比分析"),
         tr("Compare shallow and deep copies using Python's official documentation.",
            "对比 Python 浅复制和深复制，引用官方文档。")),
        ("fact_check", tr("Check a claim", "查证说法"),
         tr("Does the Moon have a dark side? Check original NASA sources.",
            "月球背面是否永远黑暗？请查证 NASA 原始资料。")),
    )
    st.markdown(tr("**Try a question**", "**试试这些问题**"))
    with st.container(key="x2-qa-examples"):
        for col, (icon, label, prompt) in zip(st.columns(3), examples):
            col.button(f"**{label}**\n\n{prompt}", icon=f":material/{icon}:", width="stretch", wrap=True,
                       on_click=_open_turn, kwargs={"prompt": prompt})


def _ready(settings):
    return bool(settings.keys[settings.text_provider] and (settings.keys["tavily"] or settings.keys["exa"]))


def panel(manager, tr, live_only, output_dir):
    from .web_layout import hero

    try:
        settings = manager.settings()
    except ValueError:
        st.error(tr("Check the configuration.", "请检查本机配置。"))
        return
    state = st.session_state
    turns = _remember(live_only)
    job = web_jobs.jobs().get("search")
    busy = web_jobs.pending("search")
    selected = turns.get(state.get("qa-view"))
    parent = turns.get(state.get("qa-parent"))
    compact = bool(turns or busy)
    hero(tr("Web Q&A", "联网问答") if compact else tr("What would you like to find?", "今天想查什么？"),
         tr("Ask a question, explore sources and check the answer.", "联网搜索公开资料，附上原文出处，可逐条核验。"),
         compact=compact)
    st.html("""<style>
    .x2-answer p {white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.85;margin:0 0 .9rem}
    .x2-answer code {color:inherit;background:#8884c016;border-radius:5px;padding:.12em .3em}
    .x2-answer a {font-weight:600;font-size:13px;color:#655ae0}
    .st-key-qa-reply [data-testid="stText"],.st-key-qa-reply pre {
        font-family:inherit;font-size:16px;line-height:1.8;white-space:pre-wrap;overflow-wrap:anywhere}
    .st-key-question [data-testid="stTextAreaRootElement"],.st-key-question textarea {
        background:transparent;border:0;box-shadow:none}
    .st-key-question textarea {padding:5px 3px;font:inherit;font-size:16px;resize:none}
    .st-key-x2-qa-examples {--tile:#584bdd;--tint:#eeecff}
    .st-key-x2-qa-examples [data-testid="stColumn"]:nth-child(2) {--tile:#198a82;--tint:#e8f6f4}
    .st-key-x2-qa-examples [data-testid="stColumn"]:nth-child(3) {--tile:#3977c9;--tint:#ebf3ff}
    .st-key-x2-qa-examples button {padding:17px;min-height:152px;align-items:flex-start;
        text-align:left;justify-content:flex-start;gap:10px;border-radius:15px;border-color:#e8e8ef;}
    .st-key-x2-qa-examples button p {font-size:13px;line-height:1.6;color:#686b7a}
    .st-key-x2-qa-examples button strong {display:block;font-size:15px;color:#232432;margin-bottom:6px}
    .st-key-x2-qa-examples button [data-has-shortcut] {align-items:flex-start;gap:10px;flex-direction:column}
    .st-key-x2-qa-examples button span:has(> [data-testid="stIconMaterial"]) {width:34px;height:34px}
    .st-key-x2-qa-examples button [data-testid="stIconMaterial"] {
        color:var(--tile);background:var(--tint);min-width:34px;height:34px;display:grid;
        place-items:center;border-radius:10px;font-size:18px}
    .st-key-x2-qa-examples button:hover {background:#f8f7ff;border-color:#cac7ed}
    @media (max-width:640px) {
        .st-key-x2-qa-examples button {min-height:0;padding:11px}
        .st-key-x2-qa-examples button [data-has-shortcut] {flex-direction:row}}
    </style>""")
    if not _ready(settings):
        st.info(tr("Live search requires Tavily or Exa and DeepSeek or Gemini.",
                   "实查需要 Tavily 或 Exa，以及 DeepSeek 或 Gemini。"))
        if live_only:
            return
    if turns and not busy:
        with st.container(horizontal=True, vertical_alignment="center"):
            with st.popover(tr("Recent questions", "最近问答"), icon=":material/history:"):
                for key, entry in reversed(turns.items()):
                    time = entry["result"].collected_at.astimezone().strftime("%H:%M")
                    label = " ".join(entry["prompt"].split())[:64].replace("[", "\\[")
                    st.button(f"{time} · {label}", key=f"qa-open-{key}", on_click=_open_turn, args=(key,),
                              width="stretch", type="tertiary")
            st.space("stretch")
            st.button(tr("New question", "新问答"), icon=":material/add:", on_click=_open_turn)
    if busy:
        conversation(state["submitted-search"]["question"],
                     tr("Searching in the background. You can switch sections.", "正在后台联网搜索，可切换功能。"))
    elif job and job.error and job.started != state.get("qa-dismissed"):
        web_jobs.show_error(job, tr)
    elif selected:
        _answer(selected, job, tr)
        with st.expander(tr("Edit and search again", "调整问题与搜索设置")):
            _compose(settings, tr, live_only, output_dir, selected["context"])
        return
    elif parent:
        conversation(parent["prompt"], tr("Previous answer", "上次回答"))
        with st.expander(tr("View answer", "查看上次回答")):
            st.text(parent["result"].answer)
        st.caption(tr("Up to three earlier questions will be included. Name specific items when following up.",
                      "追问将带上最近三个相关问题重新检索。询问答案中的具体条目时，请写出名称。"))
    context = (*parent["context"], parent["prompt"])[-3:] if parent else ()
    _compose(settings, tr, live_only, output_dir, context)
    if not busy and not parent:
        _examples(tr)
