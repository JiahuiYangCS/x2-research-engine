"""Streamlit UI endpoints for the optional site owner's browser connection."""
import json
import os
import secrets
from html import escape

import streamlit as st

from . import desktop_link as pc, session_keys
from .web_trace import PROVIDER_LABELS


def desktop_page():
    """Only the paired worker can view pending keyword searches or submit results."""
    if not pc.configured():
        st.info("设备连接未启用。")
        return
    state = st.session_state
    if state.get("pc-verified") != os.environ["X2_PC_SEARCH_PUBLIC"]:
        challenge = state.setdefault("pc-nonce", secrets.token_hex(32))
        st.html(f'<div id="pc-challenge" data-value="{challenge}">设备身份验证</div>')
        with st.form("pc-login", clear_on_submit=True):
            signature = st.text_input("签名", max_chars=128, key="pc-proof")
            if st.form_submit_button("连接设备"):
                state.pop("pc-nonce", None)
                if pc.verify_device(os.environ["X2_PC_SEARCH_PUBLIC"], challenge, signature):
                    state["pc-verified"] = os.environ["X2_PC_SEARCH_PUBLIC"]
                st.rerun()
        return

    with st.form("pc-inbox", clear_on_submit=True):
        msg = st.text_area("搜索回执", key="pc-message", max_chars=320000)
        if st.form_submit_button("提交回执"):
            try:
                pc.link.receive(pc.Packet.model_validate_json(msg))
                state["pc-received"] = state.get("pc-received", 0) + 1
            except ValueError:
                st.error("无效的搜索回执。")

    @st.fragment(run_every=1)
    def poll():
        data = escape(json.dumps(pc.link.tasks(), ensure_ascii=False, separators=(",", ":")))
        ack = state.get("pc-received", 0)
        st.html(f'<div id="pc-tasks" data-ack="{ack}" data-value="{data}">已连接</div>')
    poll()


def search_profile(tr, live_only):
    from .web_audit import _default_api_key, local_subscription
    mode = st.session_state.get("retrieval-mode") or "balanced"
    if mode not in session_keys.MODES:
        mode = "balanced"
    visitor = st.session_state.get("visitor-keys") or session_keys.current()
    api_key = visitor.get("openai")
    if mode == "expanded" and not api_key:
        if live_only and os.getenv("X2_STREAMLIT_GPT_COMPARE") == "1":
            api_key = _default_api_key(False)
        elif local_subscription():
            api_key = _default_api_key(True)
    return mode, api_key


def mode_picker(tr, mode, api_key, live_only):
    labels = {"economy": tr("Save", "经济"), "balanced": tr("Auto", "均衡"), "expanded": tr("Max", "增强")}
    with st.sidebar:
        st.segmented_control(tr("Web search", "网页搜索方式"), list(labels), format_func=labels.get,
                             default="balanced", key="retrieval-mode", width="stretch", required=True)
        if mode == "expanded":
            visitor = st.session_state.get("visitor-keys")
            own = visitor and "openai" in visitor.names
            if api_key:
                billing = tr("your API", "个人 API") if own or not live_only else tr("site API", "站点 API")
                st.caption(tr(f"Parallel sources · Up to one GPT 6.3 web search request per task ({billing}). Vane if enabled.",
                              f"多源并行 · 每个任务最多发起一次 GPT 6.3 联网补搜请求，消耗{billing}额度。可叠加 Vane。"))
            else:
                st.caption(tr("Parallel sources. Configure OpenAI to add GPT search.",
                              "多源并行。未启用 OpenAI，可在配置页填写个人密钥。"))
        elif mode == "economy":
            st.caption(tr("Try a single index first. Expand only when needed.",
                          "优先查一个索引，候选不足时补搜。"))
        else:
            st.caption(tr("Automatic routing. Choose Max to add GPT web search.",
                          "按问题自动分流。选「增强」可加入 GPT 联网补搜。"))


def visitor_choice(tr):
    if not pc.configured():
        return False
    live = pc.link.online()
    with st.sidebar:
        if live:
            st.caption(tr("Optional sources online", "可选搜索源在线") + " · " +
                       " / ".join(PROVIDER_LABELS[s] for s in sorted(live)))
        else:
            st.caption(tr("Desktop offline · cloud search available", "站长电脑离线 · 云端检索可用"))
        return st.toggle(tr("Use desktop search", "用站长电脑补搜"), value=False, disabled=not live,
                         key="pc-search-consent", persist_state="session",
                         help=tr("When enabled, search terms may go to the owner's PC for SearXNG and Vane. "
                                 "Use only public information.",
                                 "开启后，检索词会发送至站长电脑上的 SearXNG 和 Vane。仅检索公开信息。")) and bool(live)


def label(provider):
    return PROVIDER_LABELS.get(provider, "OpenAI API")


def _update_personal(action, expected=None):
    state = st.session_state
    keys = state.get("visitor-keys", session_keys.Credentials())
    name = state.get("key-provider")
    try:
        if expected and name != expected:
            raise ValueError("Provider changed")
        if action == "clear":
            keys = session_keys.Credentials()
        elif action == "restore":
            keys = keys.edited(name)
        else:
            keys = keys.edited(name, state.get("personal-input", ""))
    except ValueError:
        state["key-notice"] = "invalid"
        return
    state["visitor-keys"] = keys
    state["key-notice"] = action


def personal_settings(tr):
    active = session_keys.current()
    st.subheader(tr("Use your own API key", "使用自己的 API Key"))
    st.caption(tr("Optional. Applies to new tasks in this session only. Other services keep their defaults.",
                  "可选。只影响本次会话新发起的任务。其余服务使用默认配置，不会改动站点密钥。"))
    if active.names:
        st.info(tr("Your keys in use · ", "当前使用个人密钥 · ") + "、".join(map(label, active.names)))
    notice = st.session_state.pop("key-notice", "")
    if notice == "invalid":
        st.error(tr("Enter a key without spaces or a URL. No changes made.",
                    "请输入完整密钥，不能包含空格或网址。原配置已保留。"))
    elif notice == "apply":
        st.success(tr("Saved for this session. Access is checked when used.",
                      "已应用到本次会话。实际权限将在调用该服务时检查。"))
    elif notice:
        st.success(tr("Default configuration restored.", "已恢复默认配置。"))
    def discard_draft():
        st.session_state.pop("personal-input", None)
    name = st.selectbox(tr("Service", "要更改的服务"), session_keys.PROVIDERS,
                        format_func=label, key="key-provider", on_change=discard_draft)
    with st.form("session-key-form", clear_on_submit=True):
        st.text_input(label(name) + tr(" · New key", " · 个人密钥"), type="password", key="personal-input",
                      placeholder=tr("Paste your key", "粘贴所选服务的密钥"))
        st.form_submit_button(tr("Apply to session", "本次会话使用"), type="primary",
                              on_click=_update_personal, args=("apply", name))
    if active.names:
        with st.container(horizontal=True):
            st.button(tr("Restore this service", "此服务恢复默认"), disabled=name not in active.names,
                      key="restore-one", on_click=_update_personal, args=("restore",))
            st.button(tr("Use defaults for all", "全部恢复默认"), key="restore-all",
                      on_click=_update_personal, args=("clear",))


def cloud_services(settings, tr):
    paired = pc.configured()
    ready = pc.link.online() if paired else set()
    gpt = os.getenv("X2_STREAMLIT_GPT_COMPARE") == "1" and bool(os.getenv("OPENAI_API_KEY", "").strip())
    providers = [
        ("tavily", "Web search and reading", "网页搜索和正文"),
        ("exa", "Semantic search and reading", "语义搜索和补读"),
        ("deepseek", "Planning and review", "规划与核验"),
        ("gemini", "Video analysis", "视频理解"),
        ("youtube", "Video search", "视频检索"),
        ("hunter", "Business email checks", "商务邮箱核查"),
        ("openai", "Expanded search & comparison", "增强检索与同题对比"),
        ("searxng", "Multi-engine search", "聚合搜索"),
        ("vane", "Search with citations", "AI 补充引用"),
        ("brave", "Additional web index", "补充网页索引"),
    ]
    rows = []
    for key, en, zh in providers:
        configured = gpt if key == "openai" else bool(settings.keys.get(key) and settings.keys[key] != pc.MARKER)
        if key in session_keys.current().names:
            status = tr("Your key", "本次会话 · 个人密钥")
        elif configured:
            status = tr("Configured", "已配置")
        elif key in ("searxng", "vane") and paired:
            status = tr("PC online", "电脑在线 · 可选") if key in ready else tr("Waiting for PC", "已配对 · 等待电脑")
        elif key == "openai":
            status = tr("Bring your own key", "访客自填")
        else:
            status = tr("Missing URL", "待提供服务地址") if key in ("searxng", "vane") else tr("Missing key", "待提供密钥")
        rows.append({tr("Service", "服务"): PROVIDER_LABELS.get(key, "OpenAI API"),
                     tr("Configuration", "配置状态"): status, tr("Purpose", "用途"): tr(en, zh)})
    st.info(tr("The site manages search credentials. You can start a search directly.",
               "搜索服务由站点统一管理，可以直接检索。下方可按服务换用个人密钥。"))
    st.dataframe(rows, hide_index=True, width="stretch", height="content")
    st.caption(tr("Configured means a credential exists. Actual availability depends on quota and permissions.",
                  "已配置表示站点已保存密钥。实际调用还取决于权限与可用额度。"))
    if paired:
        st.caption(tr("Desktop search is optional. Switch it on in the sidebar to send public search terms to the owner's PC.",
                      "在侧栏开启「用站长电脑补搜」后，公开检索词会转到站长电脑。电脑离线时仍可用云端服务。"))
