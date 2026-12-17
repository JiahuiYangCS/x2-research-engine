import hmac
import os
import re
from time import time
from uuid import uuid4

import streamlit as st

from .dealer_archive import ArchiveError, DealerArchive, archive_access_matches, import_local_research


BROWSER_ACCESS_SECONDS = 12 * 60 * 60
browser_access = st.components.v2.component(
    "x2_archive_browser_access",
    html="<span hidden></span>",
    js="""
export default function ({ data, setStateValue }) {
    if (!data.read && !data.command) return;
    const key = "x2-dealer-archive-access:" + window.location.pathname;
    let token = "";
    let session = data.session;
    try {
        session = sessionStorage.getItem(key + ":session") || session;
        sessionStorage.setItem(key + ":session", session);
        if (data.command) {
            if (data.command.token) sessionStorage.setItem(key, data.command.token);
            else sessionStorage.removeItem(key);
        }
        token = sessionStorage.getItem(key) || "";
    } catch {
        // The active Streamlit session still works when browser storage is disabled.
    }
    setStateValue("access", { token, session, applied: data.command?.id ?? null });
}
""",
)


def access_signature(expires, repository, private_key, access_hash):
    message = f"x2-dealer-browser-access:v1:{repository}:{access_hash}:{expires}"
    return hmac.digest(private_key.encode(), message.encode(), "sha256").hex()


def remembered_access(token, repository, private_key, access_hash):
    if not isinstance(token, str) or not re.fullmatch(r"[0-9]{10}\.[0-9a-f]{64}", token):
        return False
    expires, signature = token.split(".")
    return int(expires) > time() and hmac.compare_digest(
        signature, access_signature(expires, repository, private_key, access_hash),
    )


def browser_command(token):
    st.session_state["archive-browser-command"] = {"id": uuid4().hex, "token": token}


def select_archive(session_dir, tr):
    repository = os.environ.get("X2_DEALER_ARCHIVE_REPO")
    private_key = os.environ.get("X2_DEALER_ARCHIVE_SSH_KEY")
    access_hash = os.environ.get("X2_DEALER_ARCHIVE_ACCESS_HASH")
    if not (repository and private_key and access_hash):
        return None
    with st.sidebar:
        st.subheader(tr("Private research archive", "私有检索档案"))
        command = st.session_state.get("archive-browser-command")
        saved = st.session_state.get("archive-browser", {}).get("access")
        if command and saved and saved.get("applied") == command["id"]:
            st.session_state.pop("archive-browser-command")
            command = None
        browser_access(key="archive-browser", data={"read": saved is None, "command": command,
                                                    "session": session_dir.name}, width=1, height=1)
        access_token = st.session_state.get("dealer-archive-token")
        allowed = remembered_access(access_token, repository, private_key, access_hash)
        if not allowed and not command and saved:
            access_token = saved.get("token")
            allowed = remembered_access(access_token, repository, private_key, access_hash)
        if not allowed:
            if saved is None:
                st.caption(tr("Checking for an open archive in this tab…", "正在恢复此标签页的档案访问…"))
            with st.form("dealer-archive-access", clear_on_submit=True):
                code = st.text_input(tr("Archive recovery code", "档案恢复码"), type="password", max_chars=128)
                submitted = st.form_submit_button(tr("Open archive", "打开档案"))
            if not submitted:
                return None
            if not archive_access_matches(code.strip(), access_hash):
                st.error(tr("The archive code is incorrect.", "档案恢复码不正确。"))
                return None
            expires = int(time()) + BROWSER_ACCESS_SECONDS
            access_token = f"{expires}.{access_signature(expires, repository, private_key, access_hash)}"
            st.session_state["dealer-archive-token"] = access_token
            browser_command(access_token)
            st.rerun()
        st.session_state["dealer-archive-token"] = access_token
        archive = DealerArchive(session_dir / "dealer-archive", repository, private_key)
        try:
            with st.spinner(tr("Loading saved dealer records…", "正在读取已保存的经销商记录…")):
                archive.open()
        except ArchiveError:
            st.error(tr("Could not open the private archive. Try again.", "私有档案暂时打不开，请重试。"))
            return None
        st.caption(tr("Dealer and web research are saved to the private archive.", "经销商和网页检索会保存到私有档案。"))
        if not st.session_state.get("dealer-archive-imported"):
            st.session_state["dealer-archive-imported"] = True
            try:
                imported = import_local_research(session_dir, archive.output_dir)
                imported += import_local_research(session_dir / "private-content", archive.output_dir)
                if imported:
                    archive.publish()
                    st.success(tr(f"Saved {imported} jobs from this session.", f"已保存当前会话里的 {imported} 个检索任务。"))
            except (OSError, ArchiveError):
                st.warning(tr("Some jobs could not be saved. Retry archive sync.",
                              "部分任务暂未保存，请重试同步档案。"))
        if st.button(tr("Sync archive", "同步档案"), key="dealer-archive-sync"):
            try:
                import_local_research(session_dir / "private-content", archive.output_dir)
                if archive.output_dir.is_dir():
                    archive.publish()
                else:
                    archive.refresh()
                st.success(tr("Archive synced.", "档案已同步。"))
            except ArchiveError:
                st.error(tr("Archive sync failed. Results remain in this session.", "同步失败，本会话里的结果仍可下载。"))
        if st.button(tr("Close archive", "关闭档案"), key="dealer-archive-close"):
            browser_command("")
            for name in ("dealer-archive-token", "dealer-archive-imported", "last-business", "trace-business",
                         "request-business", "retry-with-history-business", "last-content", "trace-content",
                         "request-content", "continue-content-queue", "archive-notice-business", "archive-notice-content"):
                st.session_state.pop(name, None)
            st.rerun()
        return archive
