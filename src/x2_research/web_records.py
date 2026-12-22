"""Read-only question and verification history under the current visitor's root."""
import json

import streamlit as st

from . import quality_history, scorecard
from .web_audit import live_jobs


def _query(kind, tr):
    return st.text_input(tr("Filter by question", "按问题查找"), key=f"records-{kind}-keyword",
                         persist_state="session").strip().casefold()


def _stamp(value):
    return str(value)[:19].replace("T", " ") + " UTC"


def _pick(rows, kind, tr):
    st.caption(tr(f"{len(rows)} records · newest first", f"共 {len(rows)} 条，按时间从新到旧排列"))
    by_id = {f"{data.get('job_id') or data.get('job')}-{stamp}": (stamp, question, data)
             for stamp, question, data in rows}
    key = f"records-{kind}-pick"
    if key in st.session_state and st.session_state[key] not in by_id:
        del st.session_state[key]
    selected = st.selectbox(tr("Open record", "选择记录"), list(by_id),
                            format_func=lambda i: f"{_stamp(by_id[i][0])} · {by_id[i][1][:72]}",
                            key=key)
    return by_id[selected][1:]


def _download(data, name, tr):
    st.download_button(tr("Download JSON", "下载记录 JSON"), json.dumps(data, ensure_ascii=False, indent=2),
                       name + ".json", "application/json", on_click="ignore", key="record-download-" + name)


def search_records(root, tr):
    st.subheader(tr("Web Q&A history", "累计联网问答记录"))
    keyword = _query("search", tr)
    rows = [(data["collected_at"], question, data) for data, question in
            (live_jobs(root, include_empty=True, kind="search") if root else [])
            if keyword in question.casefold()]
    if not rows:
        st.info(tr("No matching questions.", "暂无符合条件的联网问答记录。"))
        return
    rows.sort(key=lambda r: r[0], reverse=True)
    question, data = _pick(rows, "search", tr)
    st.text(question)
    st.caption(tr(f"{len(data['sources'])} sources · {len(data['items'])} findings",
                  f"{len(data['sources'])} 个来源 · {len(data['items'])} 条结果"))
    st.text(data["answer"] or tr("No answer obtained.", "未得到可核验的答案。"))
    with st.expander(tr("Sources and unresolved questions", "来源与尚未核实的问题")):
        for i, source in enumerate(data["sources"], 1):
            st.text(f"[{i}] {source['url']}")
        for gap in data["gaps"]:
            st.text(gap)
    _download(data, "answer-" + data["job_id"], tr)


def audit_records(root, tr):
    st.subheader(tr("Verification history", "累计联网核验记录"))
    keyword = _query("audit", tr)
    rows = [(report["results"][0]["verified_at"], report["question"], report)
            for report in (quality_history.entries(root) if root else [])
            if keyword in report["question"].casefold()]
    if not rows:
        st.info(tr("No matching verification reports.", "暂无符合条件的联网核验报告。"))
        return
    rows.sort(key=lambda r: r[0], reverse=True)
    _, report = _pick(rows, "audit", tr)
    st.text(report["question"])
    st.html(scorecard.html(report["quality"], report["labels"], report["results"][0]["verified_at"], saved=True))
    if report.get("differences"):
        with st.expander(tr("Compare answers", "双方说法差在哪些地方？")):
            st.dataframe(report["differences"], hide_index=True, width="stretch")
    with st.expander(tr("Evidence by claim", "逐条查看核验依据")):
        for arm in report["results"]:
            st.text(arm["name"])
            for row in arm["units"]:
                st.text(f"{row.get('counted', '待核')} · {row.get('text', '')}")
                st.text(row.get("note", ""))
                if row.get("evidence"):
                    st.text(row["evidence"])
    _download(report, "audit-" + report["job"], tr)
