"""Optional Streamlit add-on for local and embedded review."""
import hashlib
import json
import os

import streamlit as st

from .audit import (ASTRA, Review, align, baseline, differences,
                    domain, effective, metrics, split_text, unpack, verify)
from .config import Settings
from .overlap import dealer_overlap, is_dealer_query, overlap_lines
from .schemas import utcnow
from . import subscription, quality_history, scorecard, web_jobs, session_keys


def local_subscription():
    # Streamlit hides the client IP for loopback requests.
    host = st.context.headers.get("Host", "").lower()
    return (os.getenv("X2_STREAMLIT_LIVE_ONLY") != "1"
            and st.get_option("server.address") in ("127.0.0.1", "localhost", "::1")
            and host.split(":")[0] in ("127.0.0.1", "localhost")
            and st.context.headers.get("Origin", "") in ("http://" + host, "https://" + host)
            and st.context.ip_address in (None, "127.0.0.1", "::1", "::ffff:127.0.0.1"))


def subscription_controls(scope, mock):
    status = subscription.login_status()
    if status == "missing":
        st.warning("未找到官方 Codex CLI，请安装后重新启动 Engine C。")
        return None, False
    if status != "chatgpt":
        if status == "other":
            st.warning("Codex 当前使用其他登录方式。登录 ChatGPT 会更改本机 Codex 的登录方式。")
        if st.button("登录 ChatGPT 账号", key=scope+"login"):
            try:
                with st.spinner("请在系统浏览器完成 OpenAI 官方登录…"):
                    ok = subscription.login()
                if ok and subscription.login_status() == "chatgpt":
                    st.rerun()
                st.warning("未完成 ChatGPT 登录。")
            except Exception:
                st.warning("未能完成登录，请检查浏览器或本机 Codex 登录状态。")
        st.button("刷新登录状态", key=scope+"refresh")
        return None, False
    st.caption("已登录 ChatGPT · 消耗 Codex 订阅额度及 C 的核验额度，不会自动改用 API。")
    key = "subscription-"+scope
    clicked = st.button("开始对比 X2 和 GPT 6.3", key=scope+"subscribe", disabled=mock, type="primary")
    return st.session_state.get(key), clicked


def comparison_key(scope, origin, model, units):
    return "audit-"+fingerprint(scope, origin, model, units)


def _default_api_key(desktop):
    # A long-running Windows server can inherit a stale value after a rotation.
    # Only a loopback UI may follow updates to this user's default credential.
    if desktop and os.name == "nt" and os.getenv("X2_STREAMLIT_LIVE_ONLY") != "1":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as env:
                value, _ = winreg.QueryValueEx(env, "OPENAI_API_KEY")
                return value.strip()
        except OSError:
            pass
    return os.getenv("OPENAI_API_KEY", "").strip()


def _api_answer(question, requested, personal_key, *, desktop=False):
    # Resolve the server credential only inside the worker. An empty personal
    # key must never silently fall back to charging the deployment.
    token = _default_api_key(desktop) if personal_key is None else personal_key.strip()
    if not token:
        raise ValueError("missing credential")
    actual, rows, text = baseline(question, requested, token, include_text=True)
    if token in actual or token in text or any(token in row.model_dump_json() for row in rows):
        raise ValueError("unsafe response")
    return actual+" · "+utcnow().isoformat(), rows, text


def audit_worker(job, *, q, settings, units, other, leftkey, key, scope, origin, fetch, notice, history=None):
    # Only collect() applies this batch to session state on the UI thread.
    updates = {notice: [], "completed-"+leftkey: True}
    if fetch:
        cache, request = fetch
        job.step("正在请求 GPT 独立联网检索，等待回答")
        try:
            model, other, answer = request(job.step)
        except Exception as exc:
            job.error = "failed"
            updates[cache] = None
            updates[notice].append("未取得已完成的联网回答，请检查登录、模型权限、网络及额度。"
                                   if str(exc) != "evidence" else "未取得完成的联网搜索和带来源的回答，未计分。")
            return updates
        updates[cache] = (model, other, answer)
        key = comparison_key(scope, origin, model, other)
        job.step(f"已收到联网回答 · {len(other)} 条")
    score_key, match_key = "dealer-overlap-"+key, "matches-"+key
    if other:
        updates[score_key] = updates[match_key] = None
        if is_dealer_query(q):
            job.step("正在按商家名称去重，计算对照名单覆盖率")
            try:
                updates[score_key] = dealer_overlap(q, units, other, settings)
            except Exception:
                updates[notice].append("未能可靠提取商家名称，本次不计算名单相似度。")
    job.step("正在重新检索并回查引用网页")
    error_key = "failed-"+key
    updates[error_key] = None
    try:
        reviews = verify(q, units+other, settings, boundary=len(units), trace=job.observe)
        stamp = utcnow().isoformat()
        updates[leftkey] = (stamp, settings.text_model, reviews[:len(units)])
        if other:
            updates[key] = (stamp, settings.text_model, reviews[len(units):])
    except Exception as exc:
        job.error = "failed"
        updates[error_key] = {
            "no evidence": "没有取得可核验的网页原文，无法判断对错。可以稍后重试，或核对原回答中的来源。",
            "review too large": "本次内容过长，请缩小检索范围后重试。",
            "invalid index": "核验模型漏掉了部分条目，未生成分数，请重试。",
        }.get(str(exc), "联网取证或模型判定未完成，请检查搜索服务和模型额度后重试。")
        return updates
    if other:
        job.step("正在查找双方的共同点、分歧和遗漏")
        try:
            updates[match_key] = align(q, units, other, settings)
        except Exception:
            updates[notice].append("事实核验已完成，但未能完整匹配双方要点。可展开原文查看差异。")
    if history:
        # Save from the completed worker even when the user has already left this page.
        root, bundle, label, reference, gaps = history
        try:
            arms = [_arm(label, units, reviews[:len(units)], settings.text_model, stamp)]
            if other:
                compared_name = origin + " · " + model if fetch else reference
                arms.append(_arm(compared_name, other, reviews[len(units):], settings.text_model, stamp))
            result = _report(q, bundle, label, arms, reference=reference, gaps=gaps, live=True,
                             overlap=updates.get(score_key), alignment=updates.get("matches-"+key))
            if other:
                result["original_answers"] = [bundle.answer or [u.text for u in units],
                                              answer if fetch else [u.text for u in other]]
            quality_history.save(root, result)
        except (ValueError, OSError, KeyError, TypeError):
            updates[notice].append("核验已完成，累计记录保存失败，请下载报告。")
    return updates


def fingerprint(*args):
    return hashlib.sha256(str(args).encode()).hexdigest()[:18]


def prompt_for(request):
    if request.get("question"):
        return request["question"]
    return json.dumps(request, ensure_ascii=False) if request else ""


def rate(pair):
    a, b = pair
    return f"{a/b:.1%}" if b else "无法计算"


def compare(left, right):
    out = []
    for name, (a, b) in left.items():
        c, d = right[name]
        out.append({"指标": name, "X2": f"{rate((a,b))}  ({a}/{b})",
                    "对照": f"{rate((c,d))}  ({c}/{d})",
                    "X2 − 对照（百分点）": f"{100*(a/b-c/d):+.1f}" if b and d else "—"})
    return out


def review_table(label, units, key):
    state = st.session_state
    stamp, judge, initial = state.get(key, ("", "", [Review() for _ in units]))
    st.markdown(f"**{label}** · {len(units)} 条")
    if stamp:
        st.caption(f"机器初审 · {judge} · {stamp} · 可手动修改")
    data = [{"编号": i, "内容": u.text, "事实": r.fact, "相关性": r.relevance,
             "一手": r.primary, "核验网址": r.evidence, "依据": r.note}
            for i, (u, r) in enumerate(zip(units, initial), 1)]
    edited = st.data_editor(data, key="edit"+key+stamp, hide_index=True, width="stretch",
                            disabled=["内容", "编号"], column_config={
        "事实": st.column_config.SelectboxColumn(options=["待核", "支持", "反驳"], required=True),
        "相关性": st.column_config.SelectboxColumn(options=["待判", "相关", "无关"], required=True),
        "内容": st.column_config.TextColumn(width="large"),
        "核验网址": st.column_config.LinkColumn(width="medium"),
        "依据": st.column_config.TextColumn(width="large")})
    reviews = [Review(fact=row["事实"], relevance=row["相关性"], primary=bool(row["一手"]),
                      evidence=row["核验网址"] or "", note=row["依据"] or "") for row in edited]
    if any(effective(r) != r.fact for r in reviews):
        st.warning("缺核验网址或依据的判定仍按待核计算。")
    with st.expander("查看逐条原文、来源与核验理由", key="detail"+key):
        for i, (u, r) in enumerate(zip(units, reviews), 1):
            st.text(f"{i} · {effective(r)} · {u.text}")
            st.text("\n".join(u.urls + u.excerpts) or "未附来源")
            if r.note or r.evidence:
                st.text(f"核验依据  {r.evidence}\n{r.note}")
    return _arm(label, units, reviews, judge, stamp, initial)


def _arm(label, units, reviews, judge, stamp, initial=None):
    initial = reviews if initial is None else initial
    return {"name": label, "metrics": metrics(units, reviews), "judge": judge, "verified_at": stamp,
            "units": [dict(**u.model_dump(), **r.model_dump(), counted=effective(r),
                           edited=r != original) for u, r, original in zip(units, reviews, initial)]}


GUIDE = """X2 内部试行标准 v1 · 问答按句或分号切分，名单按记录计。整条关键内容均有支持才判支持，明确矛盾判反驳，其余待核。
已判准确率 = 支持 / (支持 + 反驳)。相关精度 = 切题 / 已判相关性的条目。核验覆盖 = 已判事实 / 总数。
证实率、反驳率和一手证据支持率分别按全部条目计算。一手指有直接权威资料支持。
附链率只反映句子所在行、段或记录带有来源。无分母显示 —。同源转载不算独立印证。
同题、同时间窗、同限制、相同粒度下比较。机器可能复用原来源或同一模型，须抽查原文。单题不能推断整体表现。"""


def live_jobs(root, *, include_empty=False, kind=None):
    from .schemas import DealerResult, ContentResult, SearchRequest, BusinessRequest, ContentRequest
    from .workflows.general import SearchResult
    for pattern, schema, request_schema in (
        ("search/*/answer.json", SearchResult, SearchRequest),
        ("*/dealers.json", DealerResult, BusinessRequest),
        ("*/content.json", ContentResult, ContentRequest),
    ):
        if kind == "search" and schema is not SearchResult:
            continue
        for path in root.glob(pattern):
            request = path.with_name("request.json")
            try:
                if not all(p.resolve().is_relative_to(root.resolve()) for p in (path, request)):
                    continue
                data = json.loads(path.read_bytes())
                if data.get("is_mock") is not False or str(data.get("job_id")) != path.parent.name:
                    continue
                result = schema.model_validate(data)
                req = request_schema.model_validate_json(request.read_bytes())
                if (result.status in ("success", "partial") and result.items) or (
                        include_empty and result.task_type == "search" and result.status != "cancelled"):
                    yield result.model_dump(mode="json"), prompt_for(req.model_dump(mode="json"))
            except (OSError, ValueError, AttributeError):
                continue


def summary_panel():
    from .audit import Report, summarize
    st.subheader("汇总同一标准下的多题报告")
    st.caption("按引擎和对照标签分组。每条等权，长答案影响较大。仅统计有输出的问题，另记无回答次数。请勿混合不同任务类型、模型或核验条件。")
    files = st.file_uploader("选择已下载的核验报告", type="json", accept_multiple_files=True)
    if files:
        try:
            reports = [Report.model_validate_json(f.getvalue()) for f in files]
            if any(r.standard != GUIDE for r in reports):
                raise ValueError("standard")
            groups = summarize(reports)
        except ValueError:
            st.error("请使用同版真实报告，同组每题只保留一次。检查是否混入重复题、模拟数据或其他文件。")
            return
        for group in groups:
            st.text("  /  ".join(group["names"]) + f"    ·    {group['questions']} 题")
            scores = group["metrics"]
            st.dataframe(compare(*scores) if len(scores) == 2 else [
                {"指标": k, "比例": rate(v), "分子": v[0], "分母": v[1]} for k, v in scores[0].items()
            ], hide_index=True, width="stretch")
        st.download_button("下载汇总", json.dumps(groups, ensure_ascii=False, indent=2),
                           "x2-summary.json", "application/json")


def live_workspace(root):
    jobs = {data["job_id"]: (data, q) for data, q in live_jobs(root, include_empty=True)} if root else {}
    for key, query in (("search-answer", "answered-question"), ("last-business", "request-business"),
                       ("last-content", "request-content")):
        result = st.session_state.get(key)
        if result and not result.is_mock and result.items and result.status in ("partial", "success"):
            request = st.session_state.get(query, "")
            jobs.setdefault(str(result.job_id), (result.model_dump(mode="json"),
                            request if isinstance(request, str) else prompt_for(request)))
    names = {"search": "问答", "business": "经销商", "content": "内容"}
    ordered = [k for k in sorted(jobs, key=lambda k: jobs[k][0]["collected_at"], reverse=True)
               if jobs[k][0]["items"] and jobs[k][0]["status"] in ("success","partial")]
    def title(job):
        data, q = jobs[job]
        title = q if data["task_type"] == "search" else " · ".join(str(data["items"][0].get(k) or "")
            for k in (("name", "country") if data["task_type"]=="business" else ("topic","title")))
        return f"{names[data['task_type']]} · {title[:65]} · {data['collected_at'][:16].replace('T',' ')} UTC · {job[:8]}"
    if ordered:
        job = st.selectbox("选择检索任务", ordered, format_func=title, key="audit-job", persist_state="session")
        data, q = jobs[job]
        panel(data, q, live=True)
    else:
        st.info("暂无可核验的实查结果。请先到联网问答、经销商检索或内容检索运行一次。")
    if root and os.getenv("X2_STREAMLIT_LIVE_ONLY") != "1":
        from .web_benchmark import panel as benchmark_panel
        with st.expander("版本评测 · 美国 FPV 经销商"):
            benchmark_panel(root, jobs)
    with st.expander("多题汇总 · 导入核验报告"):
        summary_panel()


def readable_report(report):
    lines = ["X2 搜索核验报告", report["question"], "", "结论", report["conclusion"]]
    if report.get("quality"):
        lines += scorecard.lines(report["quality"], report["labels"]) + ["", scorecard.RULES]
    if report.get("dealer_overlap"):
        lines += ["", *overlap_lines(report["dealer_overlap"], report["counts"][1]["名称"]), ""]
    for row in report["counts"]:
        lines.append(f"{row['名称']} 共 {row['总数']} 条，已证实 {row['已证实']} 条，"
                     f"有反证 {row['有反证']} 条，待核 {row['待核']} 条。")
    lines += ["", "问答按句或分号切分，名单按记录统计。待核表示证据不足，不计为错误。",
              "切题与事实正确分别评估。机器核验可能复用同一来源，结果仅适用于本题。"]
    if report.get("differences"):
        lines += ["", "双方回答的差异（左侧为 X2，右侧为对照）"]
        for diff in report["differences"]:
            lines.append(f"· {diff['要点']}（{diff['关系']}）  {diff['具体差异']}")
    for arm in report["results"]:
        lines.extend(["", arm["name"], f"核验模型 {arm['judge']}    核验时间 {arm['verified_at']}"])
        for i, item in enumerate(arm["units"], 1):
            status = {"支持": "已证实", "反驳": "有反证", "待核": "待核"}[item["counted"]]
            lines.extend(["", f"{i}. [{status}] {item['text']}",
                          item["note"] or "缺少核验依据"])
            if item["evidence"]:
                lines.append(item["evidence"])
            if item.get("edited"):
                lines.append("本条经人工修改")
    return "\n".join(lines)


def show_overlap(score, reference):
    lines = overlap_lines(score, reference)
    with st.container(border=True):
        st.subheader("经销商名单相似度")
        st.write(lines[0])
        st.write(lines[1])
        st.caption(f"共同商家数 ÷ {reference} 去重商家数。X2 多找到的商家不扣分。")
        st.caption(lines[-1])
        with st.expander("查看命中、漏掉和额外找到的商家"):
            for line in lines[2:-1]:
                st.text(line)
            st.caption("商家名由模型从两份原文分别提取。忽略大小写、空格和标点，合并已知别名。编号对应下方证据表。")
            for pair in score["shared"]:
                a, b = pair["x2"], pair["reference"]
                st.text(f"X2 {a['name']} {a['rows']}    ↔    {reference} {b['name']} {b['rows']}")


def explain_evidence(reports, names):
    with st.expander("怎么证实的？查看支持每条说法的网页和原文"):
        st.write("先用原问题重新搜索，再回读可访问的引用页面。模型用同一批网页片段核对双方说法。"
                 "整条有依据才算支持，疑似反证还要复核地区、时间和对象。证据不足保留待核。")
        st.caption("同一张名单可以支持多条说法。来源重复不增加独立证据，也无法证明商家仍在营业。")
        for name, report in zip(names, reports):
            supported = [(i, item) for i, item in enumerate(report["units"], 1) if item["counted"] == "支持"]
            sources = sorted({u["evidence"] for _, u in supported})
            st.write(f"{name} · {len(supported)} 条获支持，判定引用了 {len(sources)} 个网址")
            for url in sources:
                rows = [(i, item) for i, item in supported if item["evidence"] == url]
                st.link_button(f"{domain(url)} · {len(rows)} 条", url, key=fingerprint(report["name"], url))
                for i, item in rows:
                    st.text(f"#{i}  {item['text']}")
                    st.text(item["note"].splitlines()[0])
                for excerpt in dict.fromkeys(item["note"].partition("\n")[2] for _, item in rows):
                    if excerpt:
                        st.text("网页摘录  " + excerpt)



def verdict(reports, names):
    counts = []
    for arm, name in zip(reports, names):
        scores = arm["metrics"]
        yes, n = scores["证实率"]
        no = scores["反驳率"][0]
        counts.append({"名称": name, "总数": n, "已证实": yes, "有反证": no, "待核": n-yes-no})
    if any(row["待核"] == row["总数"] for row in counts):
        missing = "、".join(row["名称"] for row in counts if row["待核"] == row["总数"])
        text = f"证据不足，{missing} 的回答没有一条能完整判定对错。无法计算准确率，也不能当作全部答错。"
        if len(counts) > 1:
            text += "本次无法判断哪边更准确。"
    elif any(row["待核"] for row in counts):
        text = "只核实了部分内容。待核条目缺少充分证据，暂时不能判断整份回答的准确率。"
        if len(counts) > 1:
            text += "两边都有结论需要复查。" if all(r["待核"] for r in counts) else "目前无法判断哪边更准确。"
    elif len(counts) == 1:
        row = counts[0]
        text = (f"本题全部 {row['总数']} 条说法都有证据支持。" if not row["有反证"] else
                f"本题有 {row['有反证']} 条说法与证据冲突。已判准确率为 {rate((row['已证实'], row['总数']))}。")
    else:
        a, b = counts
        x, y = a["已证实"]/a["总数"], b["已证实"]/b["总数"]
        if x == y:
            text = ("两边的说法都得到证据支持，本题准确率相同。" if x == 1 else
                    f"本题双方准确率相同，均为 {x:.1%}。")
        else:
            text = (f"本题 {names[int(y>x)]} 的准确率更高。"
                    f"{names[0]} 为 {x:.1%}，{names[1]} 为 {y:.1%}。")
    return text, counts



def _report(q, bundle, label, reports, *, reference, overlap, alignment, gaps, live):
    other = len(reports) == 2
    report = dict(standard=GUIDE, question=q, job=bundle.job_id, is_mock=bundle.is_mock,
                  collected_at=bundle.collected_at, model=bundle.stats.get("text_model"),
                  exported_at=utcnow().isoformat(), results=reports)
    names = [label] + ([reference] if other else [])
    conclusion, counts = verdict(reports, names)
    parts, answered = bundle.stats.get("questions_total"), bundle.stats.get("questions_answered")
    coverage = None
    if live and type(parts) is int and type(answered) is int and 0 <= answered <= parts and 2 <= parts <= 12:
        coverage = scorecard.fraction(answered, parts)
        conclusion = f"{label} {scorecard.coverage_text(coverage)} " + conclusion.replace("本题全部", "已答内容中全部")
    report["conclusion"] = conclusion
    report["counts"] = counts
    if other and overlap is not None:
        report["dealer_overlap"] = overlap
    report["labels"] = names
    report["quality"] = scorecard.make_card(report, alignment if other and not is_dealer_query(q) else None)
    if other:
        report["comparison"] = compare(reports[0]["metrics"], reports[1]["metrics"])
        if alignment is not None:
            report["differences"] = differences(alignment, reports)
        a, b = ({domain(url) for u in arm["units"] for url in u["urls"]} for arm in reports)
        report["domains"] = {"共同来源": sorted(a & b), "X2 独有": sorted(a-b), "对照独有": sorted(b-a)}
    report["quality_rules"] = scorecard.RULES
    report["quality"]["gaps"] = len(gaps)
    if coverage:
        report["quality"]["question_coverage"] = coverage
        report["question_items"] = bundle.stats.get("question_items", {})
        report["open_questions"] = gaps
    requested, found = bundle.stats.get("requested_businesses"), bundle.stats.get("distinct_businesses")
    if live and type(requested) is int and type(found) is int and requested > 0:
        report["quality"]["business_count"] = scorecard.fraction(found, requested)
    report["pipeline"] = bundle.stats.get("pipeline", "legacy")
    return report


def draw_card(target, report, *, saved=False):
    with target.container():
        st.html(scorecard.html(report["quality"], report["labels"],
                               report["results"][0]["verified_at"], saved))
        first = report["results"][0]["units"]
        issues = [u for u in first if u["counted"] != "支持" or u["relevance"] != "相关"]
        if issues:
            with st.expander(f"为什么没拿满分？查看 {len(issues)} 条原因"):
                for item in sorted(issues, key=lambda row: row["counted"] != "反驳"):
                    st.text(f"{item['counted']} · {item['relevance']}　{item['text']}")
                    st.text(item["note"].partition("\n")[0] or "暂无足够依据。")
                    for url in item.get("urls", []):
                        st.text(url)
        if saved:
            with st.expander("上次评分详情与下载"):
                st.text(scorecard.RULES)
                if "dealer_overlap" in report:
                    show_overlap(report["dealer_overlap"], report["labels"][1])
                explain_evidence(report["results"], report["labels"])
                st.download_button("下载上次报告", readable_report(report).encode("utf-8-sig"),
                                   "quality.txt", "text/plain", on_click="ignore")
                st.download_button("下载上次报告 JSON", json.dumps(report, ensure_ascii=False, indent=2),
                                   "quality.json", "application/json", on_click="ignore")


def panel(data, question, label="X2 C", *, live=False):
    if live and (data.get("is_mock") is not False or not data.get("job_id")):
        st.warning("此入口只接受 Engine C 实查任务。")
        return
    try:
        bundle, units = unpack(data)
    except (ValueError, TypeError, AttributeError):
        st.warning("文件格式不匹配，请使用 X2 结果 JSON。")
        return
    if not units:
        st.info("没有可核验的条目。空结果应另记为未回答。")
        return
    state = st.session_state
    root = fingerprint(label, bundle.job_id, units)
    settings = Settings.load()
    cloud = os.getenv("X2_STREAMLIT_LIVE_ONLY") == "1"
    address = st.get_option("server.address")
    local = live and not cloud and address in ("127.0.0.1", "localhost", "::1")
    hero = st.empty()
    if live and bundle.stats.get("intent") == "directory":
        from .benchmark import scope as in_benchmark
        if in_benchmark(question):
            from .web_benchmark import directory_summary
            directory_summary([item.text for item in bundle.items])
    controls = st.container()
    details = st.expander("检索原文与核验明细") if live else st.container()
    history_root = (settings.output_dir if local else state.get("private-record-root")) if live else None
    prior = quality_history.load(history_root, bundle.job_id, question) if history_root else None
    if bundle.is_mock:
        st.warning("模拟结果 · 仅演示流程，不计入真实评测。")
    if live:
        with details.expander("原始回答与检索条件"):
            q = question
            st.text_area("原问题或检索条件", q, key=root+"q", disabled=True)
            st.text(bundle.answer or "\n".join(u.text for u in units))
            st.caption(f"检索时间 {bundle.collected_at} · 任务 {bundle.job_id}")
            st.json(bundle.stats, expanded=False)
    else:
        q = controls.text_area("同题评测 · 原问题或检索条件", question, key=root+"q")
    if not q.strip():
        st.info("请先填写原始问题，确保两边使用相同条件。")
        return
    scope = fingerprint(root, q)
    modes = ["只核验 X2", "GPT 6.3 同题对比"] if live else [
        "GPT 6.3 同题对比", "只核验 X2", "粘贴 ChatGPT 联网结果", "OpenAI API 联网"]
    mode = controls.radio("核验方式", modes, horizontal=True, key=scope, label_visibility="collapsed", persist_state="session")
    leftkey = "audit-"+fingerprint(scope, mode)
    arms = [(label, units, leftkey)]
    if web_jobs.pending("audit"):
        # Keep transient manual/API input only in the current session.
        for suffix in ("name", "api", "token", mode+"answer"):
            if scope+suffix in state:
                state[scope+suffix] = state[scope+suffix]
        hero.info("正在后台联网核验，可在底部实时终端查看进度。")
        return
    notice = "audit-notice-"+leftkey
    for warning in state.pop(notice, []):
        st.warning(warning)
    completed = state.pop("completed-"+leftkey, False)
    other, answer, run_pair, fetch = [], "", False, None
    astra = mode == "GPT 6.3 同题对比"
    via_api = mode.startswith("OpenAI")
    via_subscription = False
    desktop = local_subscription() if astra or via_api else False
    visitor = session_keys.current()
    override = visitor.get("openai")
    if astra:
        if bundle.stats.get("provider_attempts", {}).get("openai"):
            controls.info("本次 X2 检索已调用 GPT 补搜。对比会单独请求 GPT，双方的搜索来源可能重叠。要测独立表现可选均衡模式重新检索。")
        options = ["API 自动联网"]
        if desktop:
            options.append("ChatGPT 账号订阅 · Codex")
        if not live:
            options.append("粘贴 ChatGPT 6.3 网页回答")
        default = int(len(options) > 1 and options[1].startswith("ChatGPT 账号") and
                      subscription.login_status() == "chatgpt" and not (override or _default_api_key(desktop)))
        method = controls.radio("获取 GPT 6.3 回答", options, index=default, horizontal=True,
                          key=scope+"source", persist_state="session") if len(options)>1 else options[0]
        via_api = method.startswith("API")
        via_subscription = method.startswith("ChatGPT 账号")
    if via_subscription:
        with controls:
            result, run_pair = subscription_controls(scope, bundle.is_mock)
        if run_pair:
            def request_subscription(progress):
                rows, text = subscription.subscription_answer(q, progress=progress)
                return f"请求模型 {ASTRA} · {utcnow().isoformat()}", rows, text
            fetch = ("subscription-"+scope, request_subscription)
        if result:
            model, other, answer = result
    elif mode.startswith("粘贴") or (astra and not via_api):
        model = "ChatGPT 6.3 · 手工录入，版本未验证" if astra else st.text_input("实际模型和检索日期（未知请注明）", key=scope+"name")
        answer = st.text_area("粘贴同题回答，引用网址放在同行", key=scope+mode+"answer")
        if model.strip():
            other = split_text(answer)
        st.caption("手工录入的模型及联网状态由录入者确认。")
    elif via_api:
        requested = ASTRA if astra else st.text_input("账号可调用且支持联网的模型 ID", key=scope+"api")
        configured = bool(_default_api_key(desktop))
        # An unflagged remote app must not inherit the desktop's one-click API.
        # Preserve direct (no HTTP request) use by the standalone review tool.
        use_server = configured and not cloud and (
            desktop or (not address and not st.context.headers and not live))
        # Only the fixed-model comparison of an Engine C result may use the
        # public deployment's budget. Imports and free-form models stay BYO.
        if override:
            use_server = False
            controls.caption("OpenAI 正在使用「API 密钥配置」中本次会话的个人密钥。")
        elif cloud and live and astra and configured and os.getenv("X2_STREAMLIT_GPT_COMPARE") == "1":
            source = controls.radio("GPT 联网额度", ["站点 API 额度", "使用自己的 API Key"],
                                    horizontal=True, key=scope+"billing", persist_state="session")
            use_server = source == "站点 API 额度"
        personal_key = None if use_server else override or controls.text_input(
            "OpenAI API Key（仅本次会话）", type="password", key=scope+"token").strip()
        if personal_key == "":
            controls.info("请填写密钥或切换到其他可用通道。")
        cache_key = fingerprint(scope, requested, mode, use_server, visitor.revision)
        budget = "站点 API 额度" if cloud and use_server else "你的 API 额度"
        controls.caption(f"将原问题发送给 {requested}，消耗{budget}和 X2 核验额度。")
        if controls.button("开始对比 X2 和 GPT 6.3" if astra else "运行同题联网对照", type="primary",
                     disabled=bundle.is_mock or not requested.strip() or personal_key == "", key=scope+"call"):
            def request_api(progress):
                return _api_answer(q, requested.strip(), personal_key, desktop=desktop)
            fetch = (cache_key, request_api)
        if cache_key in state:
            model, other, answer = state[cache_key]
    origin = "ChatGPT 订阅 · Codex" if via_subscription else "OpenAI API 联网" if via_api else mode
    comparing = mode != "只核验 X2"
    auto = via_api or via_subscription
    if comparing and not other and not fetch:
        if prior:
            draw_card(hero, prior, saved=True)
        elif not auto:
            st.caption("请填写模型并粘贴回答。")
        return
    if other:
        arms.append((origin+" · "+model, other, comparison_key(scope, origin, model, other)))
        match_key = "matches-"+arms[1][2]
    key = arms[-1][2]
    score_key = "dealer-overlap-"+key
    reference = "GPT 6.3" if astra else "对照"
    error_key = "failed-"+key
    stamps = [state.get(k, ("",))[0] for _, _, k in arms]
    ready = all(stamps) and len(set(stamps)) == 1
    if not auto or ((not ready or error_key in state) and not fetch):
        action = "用已有回答重新核验" if auto else "联合核验并逐项比较" if other else "联网核验 X2"
        with controls.container(horizontal=True, vertical_alignment="center"):
            run_pair = st.button(action, type="secondary" if auto else "primary",
                                 key=scope+"run", disabled=bundle.is_mock)
            if not comparing:
                st.caption("重新搜索并回查来源，消耗检索和模型额度。")
    if run_pair or fetch:
        history = (history_root, bundle, label, reference, data.get("gaps") or []) if history_root else None
        web_jobs.submit_audit(lambda job: audit_worker(
            job, q=q, settings=settings, units=units, other=other, leftkey=leftkey, key=key,
            scope=scope, origin=origin, fetch=fetch, notice=notice, history=history), comparing=comparing)
        return
    if error_key in state:
        hero.warning("本次核验未完成。" + state[error_key])
        if other and score_key in state:
            show_overlap(state[score_key], reference)
    elif not ready:
        if prior:
            draw_card(hero, prior, saved=True)
        else:
            hero.info("尚未核验。点击联网核验，查看搜索得分、精准度和证据支持率。")
    board = details.container()
    if other:
        with details.expander("查看双方原始回答"):
            a, b = st.columns(2)
            a.markdown("**"+label+"**")
            a.text(bundle.answer or "\n".join(u.text for u in units))
            b.text(arms[1][0])
            b.text(answer)
    if error_key in state or not ready:
        return
    with details.expander("人工复核 · 修改判定"):
        st.caption("判支持或反驳须填写核验网址和依据。重新核验会替换本次修改。")
        reports = [review_table(*arm) for arm in arms]
    if live:
        from .benchmark import facts
        state["audit-facts-"+bundle.job_id] = facts(reports[0]["units"])
    left = reports[0]["metrics"]
    report = _report(q, bundle, label, reports, reference=reference, live=live, gaps=data.get("gaps") or [],
                     overlap=state.get(score_key) if other else None, alignment=state.get(match_key) if other else None)
    names, counts, conclusion = report["labels"], report["counts"], report["conclusion"]
    draw_card(hero, report)
    with board:
        if "dealer_overlap" in report:
            with st.expander("商家名单 · 查看相同和遗漏的商家"):
                show_overlap(report["dealer_overlap"], reference)
        with st.expander("哪些说法需要复查？"):
            st.subheader("本次对比结论" if other else "本次核验结论")
            st.write(conclusion)
            for col, row in zip(st.columns(len(counts)), counts):
                with col:
                    st.markdown(f"**{row['名称']}　共 {row['总数']} 条**")
                    st.write(f"已证实 {row['已证实']} 条　有反证 {row['有反证']} 条　待核 {row['待核']} 条")
                    if row["已证实"] + row["有反证"] and row["待核"]:
                        st.caption(f"能判断的 {row['已证实']+row['有反证']} 条中，{row['已证实']} 条得到支持。")
            st.caption("按整句或整条记录统计，一句话可能包含多家商户。仅代表本题，机器判断可复核。")
            if other:
                st.caption(f"同轮核验 · {origin} · {reports[0]['judge']}")
            else:
                st.caption("本轮只核验了 X2，未做 GPT 对比。")
            problems = [(name, item) for name, arm in zip(names, reports) for item in arm["units"]
                        if item["counted"] != "支持"]
            if problems:
                problems.sort(key=lambda pair: pair[1]["counted"] != "反驳")
                name, item = problems[0]
                st.markdown("**优先检查这一条**")
                st.text(f"{name} · {item['counted']}\n{item['text'][:220]}")
                st.text((item["note"] or "缺少可核对的来源或理由。").splitlines()[0])
                if len(problems) > 1:
                    with st.expander(f"查看其余 {len(problems)-1} 条问题"):
                        for name, item in problems[1:]:
                            st.text(f"{name} · {item['counted']}　{item['text']}")
                            st.text((item["note"] or "缺少可核对的来源或理由。").splitlines()[0])
        if other:
            report["original_answers"] = [bundle.answer or [u.text for u in units], answer]
            if "differences" in report:
                rows = report["differences"]
                with st.expander("双方说法差在哪些地方？"):
                    st.caption("说法一致也可能有误。双方有冲突时，请核对各自来源。")
                    st.dataframe(rows, hide_index=True, width="stretch")
        explain_evidence(reports, names)
        with st.expander("详细指标与计算方法"):
            st.text(scorecard.RULES)
            st.info("相关精度只衡量是否切题。只有能用证据判断对错的条目才计入已判准确率。")
            st.text(GUIDE)
            if other:
                st.dataframe(report["comparison"], hide_index=True, width="stretch")
                for name, hosts in report["domains"].items():
                    st.text(name+"  "+(", ".join(hosts) or "无"))
            else:
                st.table([{"指标": k, "结果": rate(v), "条数": f"{v[0]} / {v[1]}"} for k,v in left.items()])
        if other:
            with st.expander("逐项对照 · 哪些要点遗漏或有误"):
                targets = st.text_area("按原问题预设必答要点，每行一个", key=scope+"targets")
                points = list(dict.fromkeys(s.strip() for s in targets.splitlines() if s.strip()))
                if points:
                    choices = ["待判", "正确覆盖", "遗漏", "有误"]
                    report["checklist"] = st.data_editor(
                        [{"要点": s, "X2": "待判", "对照": "待判"} for s in points],
                        disabled=["要点"], hide_index=True, key=fingerprint(arms, points),
                        column_config={k: st.column_config.SelectboxColumn(options=choices, required=True)
                                       for k in ("X2", "对照")})
                    for k in ("X2", "对照"):
                        count = sum(row[k] == "正确覆盖" for row in report["checklist"])
                        st.text(f"{k} 正确覆盖 {count} / {len(points)} 个必答要点")
        with st.container(horizontal=True):
            st.download_button("下载易读报告 · TXT", readable_report(report).encode("utf-8-sig"),
                               "x2-summary.txt", "text/plain", key=scope+"readable", on_click="ignore")
            st.download_button("下载核验报告 · JSON", json.dumps(report, ensure_ascii=False, indent=2),
                               "x2-audit.json", "application/json", key=scope+"download", on_click="ignore")
        if history_root and completed:
            try:
                quality_history.save(history_root, report)
            except (OSError, ValueError):
                st.warning("评分未能保存到累计记录，请下载报告。")



