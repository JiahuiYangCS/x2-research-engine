"""Local benchmark history and explicit version labels."""
import json
from statistics import mean

import streamlit as st

from .audit import unpack
from .benchmark import CATALOG, QUESTION, SOURCES, VERSION, Trial, export, scope, score, store_trial, trials
from .config import Settings
from .overlap import extract_merchants
from .schemas import SearchRequest


def directory_summary(names):
    result = score(names)
    hits, count = result["美国目录命中"], result["候选数"]
    if not count:
        return
    st.write(f"固定名单覆盖 **{hits}/{len(CATALOG)}**（{hits/len(CATALOG):.1%}）　"
             f"候选中命中 **{hits}/{count}**（{hits/count:.1%}）")
    st.caption("固定目录只用于衡量这道题。目录外的商家不一定有误，仍按相同规则核验。")


def row(label, s):
    return {"记录": label, "去重候选": s["候选数"], "有据可查": s["有据可查"],
            "有据占比": f"{s['有据占比']:.1%}" if s["候选数"] else "无结果",
            "固定名单覆盖": f"{s['美国目录命中']}/{len(CATALOG)} · {s['固定名单覆盖率']:.1%}",
            "地域待查": s["仅加拿大目录"], "目录外待核": s["目录外待核"]}


def panel(root, jobs):
    st.subheader("版本评测 · 美国 FPV 经销商")
    st.caption(f"固定题目「{QUESTION}」 · {VERSION} · 每家只算一次。")
    records = trials(root)
    results = [export(t) for t in records]
    if records:
        table = []
        for t, report in zip(records, results):
            table.append(row(t.version + " · X2", report["x2"]))
            if "gpt" in report:
                table.append(row(t.version + " · GPT", report["gpt"]))
        st.dataframe(table, hide_index=True, width="stretch")
        st.caption("有据可查 = 固定美国目录命中 + 目录外另行核实。地域待查和其他未核实名单不算错。"
                   "本表只测商家线索，不能证明授权、地址和联系方式全部正确。")
        with st.expander("按版本比较同预算的多次运行"):
            groups = {}
            for t, report in zip(records, results):
                groups.setdefault((t.version, json.dumps(t.budget, sort_keys=True)), []).append(report["x2"])
            for (label, budget), scores in groups.items():
                n = sum(s["候选数"] for s in scores)
                valid = sum(s["有据可查"] for s in scores)
                pct = f"{valid/n:.1%}" if n else "无结果"
                st.text(f"{label} · {len(scores)} 次 · 平均有据商家 {valid/len(scores):.1f} 家 · "
                        f"有据占比 {pct} · 平均固定覆盖 {mean(s['固定名单覆盖率'] for s in scores):.1%}")
                st.caption(budget)
            st.caption("历史两轮没有版本标签，仅用于观察波动。同版本请用相同标签，预算不同时分开看。")
        with st.expander("X2 事实核验 · 按说法统计"):
            st.caption("这里只统计 X2 回答中的说法，不能当作门店正确率。待核越多，已判准确率越不能代表整份回答。")
            for t in records:
                if t.fact_counts is None:
                    st.text(f"{t.version} · 登记时没有核验结果")
                    continue
                yes, no, pending = t.fact_counts
                accuracy = f"{yes/(yes+no):.1%}" if yes+no else "无法计算"
                st.text(f"{t.version} · 支持 {yes} · 反证 {no} · 待核 {pending} · 已判准确率 {accuracy}")
        with st.expander("核对名单、依据与下载"):
            index = st.selectbox("评测记录", list(range(len(records))), index=len(records)-1,
                                 format_func=lambda i: records[i].version + " · " + records[i].collected_at)
            report = results[index]
            for name in ("x2", "gpt"):
                if name not in report:
                    continue
                s = report[name]
                st.write(name.upper())
                st.text("另行核实  " + ("、".join(s["额外核实"]) or "无"))
                for key in ("地域待查", "待核", "未命中"):
                    st.text(key + "  " + ("、".join(s[key]) or "无"))
                st.dataframe([{"商家": k, "证据": "、".join(v)} for k,v in
                              {**s["命中"], **s["额外核实"]}.items()], hide_index=True)
            st.caption("列表中出现的名称可能包含跨区例子或否定句，请回看原文。")
            for source, url in SOURCES.items():
                st.markdown(f"[{source}]({url})")
            st.download_button("下载本次版本评测", json.dumps(report, ensure_ascii=False, indent=2),
                               "benchmark.json", "application/json", on_click="ignore")
    known = {str(t.job) for t in records}
    available = [k for k, (d, q) in jobs.items() if d["task_type"]=="search" and scope(q) and k not in known]
    if not available:
        st.info(f"新版本请到联网问答运行「{QUESTION}」，再回这里登记。已登记的任务不会重复计算。")
        return
    job = st.selectbox("未登记的同题任务", sorted(available, key=lambda j: jobs[j][0]["collected_at"], reverse=True),
                       format_func=lambda k: jobs[k][0]["collected_at"]+" · "+k[:8])
    version = st.text_input("版本名称", placeholder="例如 C 1.1，同版本多次检索请填相同名称", max_chars=90)
    structured = jobs[job][0]["stats"].get("intent") == "directory"
    st.caption(("已逐家列出商家，登记时直接读取名单，不再调用模型。" if structured else
                "登记时从本次回答提取名单，使用 C 的文本模型额度，无需调用 GPT。") +
               "要记录事实判定，请先核验同一任务。")
    empty = st.checkbox("若未提取到商家，确认将本次计为零家", key="empty-benchmark-"+job)
    if st.button("登记本次结果并与历史比较", disabled=not version.strip()):
        try:
            data, q = jobs[job]
            path = root / "search" / job / "request.json"
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError
            req = SearchRequest.model_validate_json(path.read_bytes())
            if q != req.question:
                raise ValueError
            if structured:
                names = [item["text"] for item in data["items"]]
            else:
                units = unpack(data)[1]
                extracted = extract_merchants(q, units, Settings.load()) if units else {}
                names = [v["name"] for v in extracted.values()]
            if not names and not empty:
                st.warning("没有提取到商家，请确认原回答确实为空后再记零。")
                return
            trial = Trial(job=job, version=version.strip(), question=q, collected_at=data["collected_at"],
                          names=names, budget=req.model_dump(exclude={"question"}),
                          fact_counts=st.session_state.get("audit-facts-"+job),
                          status=data["status"], is_mock=data["is_mock"])
            store_trial(root, trial)
        except Exception:
            st.warning("未登记，请检查任务文件、模型配置或是否已登记。")
        else:
            st.rerun()
