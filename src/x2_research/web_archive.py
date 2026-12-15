import os

import streamlit as st

from .dealer_archive import ArchiveError, DealerArchive, archive_access_matches, import_local_dealers


def select_archive(session_dir, tr):
    repository = os.environ.get("X2_DEALER_ARCHIVE_REPO")
    private_key = os.environ.get("X2_DEALER_ARCHIVE_SSH_KEY")
    access_hash = os.environ.get("X2_DEALER_ARCHIVE_ACCESS_HASH")
    if not (repository and private_key and access_hash):
        return None
    with st.sidebar:
        st.subheader(tr("Private dealer archive", "私有经销商档案"))
        opening = st.session_state.get("dealer-archive-unlocked") != access_hash
        if opening:
            with st.form("dealer-archive-access", clear_on_submit=True):
                code = st.text_input(tr("Archive recovery code", "档案恢复码"), type="password", max_chars=128)
                submitted = st.form_submit_button(tr("Open archive", "打开档案"))
            if not submitted:
                return None
            if not archive_access_matches(code.strip(), access_hash):
                st.error(tr("The archive code is incorrect.", "档案恢复码不正确。"))
                return None
        archive = DealerArchive(session_dir / "dealer-archive", repository, private_key)
        try:
            archive.open()
        except ArchiveError:
            st.error(tr("Could not open the private archive. Try again.", "私有档案暂时打不开，请重试。"))
            return None
        st.session_state["dealer-archive-unlocked"] = access_hash
        st.caption(tr("Dealer research is saved to the private archive.", "经销商检索结果会保存到私有档案。"))
        if opening:
            try:
                if imported := import_local_dealers(session_dir, archive.output_dir):
                    archive.publish()
                    st.success(tr(f"Saved {imported} jobs from this session.", f"已保存当前会话里的 {imported} 个经销商任务。"))
            except (OSError, ArchiveError):
                st.warning(tr("Some jobs could not be saved. Retry archive sync.",
                              "部分任务暂未保存，请重试同步档案。"))
        if st.button(tr("Sync archive", "同步档案"), key="dealer-archive-sync"):
            try:
                if archive.output_dir.is_dir():
                    archive.publish()
                else:
                    archive.refresh()
                st.success(tr("Archive synced.", "档案已同步。"))
            except ArchiveError:
                st.error(tr("Archive sync failed. Results remain in this session.", "同步失败，本会话里的结果仍可下载。"))
        if st.button(tr("Close archive", "关闭档案"), key="dealer-archive-close"):
            for name in ("dealer-archive-unlocked", "last-business", "trace-business", "request-business",
                         "retry-with-history-business"):
                st.session_state.pop(name, None)
            st.rerun()
        return archive
