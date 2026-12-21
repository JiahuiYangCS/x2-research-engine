"""Streamlit adapter for general web questions."""
import streamlit as st
from pydantic import ValidationError

from .engine import run_research
from .schemas import SearchRequest


def panel(manager, tr, live_only, output_dir):
    try:
        settings = manager.settings()
    except ValueError:
        st.error(tr("Check the configuration.", "请检查本机配置。"))
        return
    ready = bool(settings.keys[settings.text_provider] and (settings.keys["tavily"] or settings.keys["exa"]))
    if not ready:
        st.info(tr("Live search requires Tavily or Exa and DeepSeek or Gemini.",
                   "实查需要 Tavily 或 Exa，以及 DeepSeek 或 Gemini。"))
        if live_only:
            return
    with st.form("general-question"):
        question = st.text_area(tr("Question", "想查什么？"), max_chars=1500, key="question",
                                placeholder=tr("Compare two approaches and cite the original documentation.",
                                               "例如：比较 Python 浅复制和深复制，引用官方文档。"))
        with st.expander(tr("Search settings", "搜索设置")):
            left, right = st.columns(2)
            rounds = left.number_input(tr("Maximum rounds", "最多轮数"), 1, 4, 3)
            calls = right.number_input(tr("Request budget", "请求次数上限"), 1, 150, 45)
            allow = left.text_input(tr("Allow domains, comma separated", "只引用这些域名，逗号分隔"))
            block = right.text_input(tr("Exclude domains", "排除域名，逗号分隔"))
            vane = st.checkbox(tr("Include Vane", "额外调用 Vane"), disabled=not settings.keys.get("vane"))
        mock = False if live_only else st.checkbox(tr("Offline example", "离线示例"), value=not ready,
                                                   disabled=not ready, key="search-mock")
        st.caption(tr("Live search sends the question to configured providers and uses API quota.",
                      "实查会向已配置的服务发送问题或查询词，并消耗 API 额度。"))
        submit = st.form_submit_button(tr("Search", "联网查询"), type="primary")
    if submit:
        def hosts(value):
            return [s.strip() for s in value.replace("，", ",").split(",") if s.strip()]
        try:
            req = SearchRequest(question=question, rounds=rounds, max_calls=calls, use_vane=vane,
                                allowed_domains=hosts(allow), blocked_domains=hosts(block))
        except ValidationError:
            st.warning(tr("Enter a question and plain domain names.", "请填写问题，域名只填主机名，例如 docs.python.org。"))
            return
        with st.status(tr("Reading and checking sources…", "正在检索网页并核对原文…")) as state:
            def show_step(message):
                if message.startswith(("Search round", "Web search input", "Readable pages", "Remaining gaps")):
                    st.text(message)
            result = run_research(req, config=settings.path, output_dir=output_dir, mock=mock, progress=show_step)
            state.update(label=result.status, state="error" if result.status == "failed" else "complete")
        st.session_state["search-answer"] = result
        st.session_state["answered-question"] = settings.redact(req.question)
    result = st.session_state.get("search-answer")
    if not result:
        return
    if result.is_mock:
        st.info(tr("Offline example", "离线示例，未联网。"))
    st.subheader(tr("Answer", "回答"))
    st.text(st.session_state.get("answered-question", ""))
    if result.stats.get("searxng_status"):
        st.caption(tr("SearXNG upstream unavailable. Other sources continued.",
                      "SearXNG 上游异常且未返回结果，本次已跳过后续调用。"))
    if result.answer:
        st.text(result.answer)
    for error in result.errors:
        st.warning(error.message)
    for gap in result.gaps:
        st.text(tr("Unresolved · ", "尚未核实 · ") + gap)
    for i, source in enumerate(result.sources, 1):
        quotes = list(dict.fromkeys(c.quote for f in result.items for c in f.citations if c.page == i))
        with st.expander(f"[{i}] {source.title or source.url}", expanded=bool(quotes)):
            st.link_button(source.url[:95], source.url, key=f"source-{i}")
            st.caption(f"{source.reader} · {', '.join(source.discovered_by)}")
            for quote in quotes:
                st.text(quote)
    with st.expander(tr("Run statistics", "运行统计")):
        st.json(result.stats)
    st.download_button(tr("Download JSON", "下载问答 JSON"), result.model_dump_json(indent=2),
                       "answer.json", "application/json", on_click="ignore")
