"""Search quality indicators. A comparison never counts as evidence."""
from html import escape

from .audit import Review, effective

RULES = """X2 搜索质量评分 v1（内部试行）
总分 = 同时切题且有证据支持的条数 ÷ 全部条数 × 100。待核项暂不得分，不计为错误。
精准度 = 切题条数 ÷ 已判相关性的条数。可靠度用证据支持率表示，即获支持条数 ÷ 全部条数。
未能判定任何事实时暂不评分。问答按句或分号、名单按记录统计，不评估整个市场。
问题覆盖率 = 能对应到独立、有引文答案的问句数 ÷ 本轮明确的问句数。仅统计以问号分隔的 2 到 12 个问题，单列展示。已答内容的得分不包含漏答项。
名单相似度 = 命中的对照商家 ÷ 对照商家总数。普通问答按对照条目计算，仅全部对应要点一致才算命中。
相似度独立显示，不计入总分。网页支持不保证事实无误，结果仅供本题复核。"""


def fraction(hits, total):
    return {"hits": hits, "total": total, "percent": round(100 * hits / total, 1) if total else None}


def indicators(rows):
    reviews = [Review.model_validate(r) for r in rows]
    facts = [effective(r) for r in reviews]
    count = len(rows)
    supported = facts.count("支持")
    refuted = facts.count("反驳")
    judged = sum(r.relevance != "待判" for r in reviews)
    good = sum(r.relevance == "相关" and f == "支持" for r, f in zip(reviews, facts))
    return {"score": round(100 * good / count, 1) if judged and supported+refuted else None,
            "usable": good, "supported": supported, "refuted": refuted, "total": count,
            "unresolved": count-supported-refuted,
            "precision": fraction(sum(r.relevance == "相关" for r in reviews), judged),
            "reliability": fraction(supported, count) if supported+refuted else fraction(0, 0)}


def make_card(report, alignment=None):
    arms = [indicators(arm["units"]) for arm in report["results"]]
    overlap = report.get("dealer_overlap")
    similarity, kind = None, "要点"
    if overlap is not None and len(arms) == 2:
        kind = "商家"
        similarity = fraction(overlap["matched"], overlap["reference_total"])
    elif alignment is not None and len(arms) == 2:
        relations = [[] for _ in range(arms[1]["total"])]
        for m in alignment.matches:
            for idx in m.right:
                relations[idx-1].append(m.relation)
        if relations and all(relations):
            similarity = fraction(sum(set(r)=={"一致"} for r in relations), len(relations))
    return {"version": "quality-v1", "arms": arms, "similarity": similarity, "unit": kind}


def percent(pair):
    return f"{pair['percent']:g}%" if pair and pair["percent"] is not None else "待核"


def takeaway(s):
    if not s["supported"] and not s["refuted"]:
        return "证据不足，暂时不能判断对错。"
    if s["score"] is None:
        return "尚未判定是否切题，暂不评分。"
    return f"共 {s['total']} 条，{s['usable']} 条切题且有依据，{s['refuted']} 条有反证，{s['unresolved']} 条待核。"


def lines(card, names):
    result = []
    for name, s in zip(names, card["arms"]):
        score = "暂不评分" if s["score"] is None else f"{s['score']:g} 分"
        result.append(f"{name}  {score}  ·  精准度 {percent(s['precision'])}  ·  可靠度 {percent(s['reliability'])}")
        result.append(takeaway(s))
    if card["similarity"] is not None:
        result.append(f"{card['unit']}相似度 {percent(card['similarity'])}")
    if card.get("business_count"):
        result.append(business_count_text(card["business_count"]))
    if card.get("question_coverage"):
        result.append(coverage_text(card["question_coverage"]))
    return result


def coverage_text(pair):
    note = "请查看尚未核实的问题。" if pair["hits"] < pair["total"] else "各问均有对应回答。"
    return f"问题覆盖率 {percent(pair)} · 已答 {pair['hits']}/{pair['total']} 问。{note}"


def business_count_text(count):
    return f"商家数量达成率 {percent(count)} · 去重后返回 {count['hits']}/{count['total']} 家，独立于事实得分。"


STYLE = """<style>
.x2q{font-family:inherit;color:#102b3d;background:#f5f9fa;border:1px solid #cfdee4;border-radius:15px;overflow:hidden}
.x2q .head{padding:12px 20px;display:flex;flex-wrap:wrap;gap:4px 14px;justify-content:space-between;align-items:center}
.x2q .sub{font-size:13px;color:#52697b}
.x2q .grid{display:grid;grid-template-columns:1.12fr repeat(3,1fr);background:white;border-block:1px solid #dce7eb}
.x2q .cell{padding:17px 20px;min-width:0;border-right:1px solid #e3ecef;display:flex;flex-direction:column;gap:6px;font-size:14px}
.x2q .value{font-size:clamp(21px,2.35vw,34px);line-height:1.25;font-weight:700;letter-spacing:-.03em}
.x2q .total{background:#4639ad;color:#fff}
.x2q .total .sub{color:#e2e0ff}
.x2q .track{border-radius:4px;height:5px;background:#e5eef2;overflow:hidden}
.x2q .fill{height:100%;background:#087d72}
.x2q .total .track{background:#675bc2}.x2q .total .fill{background:#c4bfff}
.x2q .foot{padding:13px 20px;font-size:14px;line-height:1.7}
.x2q .other{padding:10px 20px;background:#e7eff4;font-size:14px}
.x2q .incomplete{padding:12px 20px;background:#fff1d7;color:#854200;font-size:15px;font-weight:650}
@media(max-width:800px){.x2q .grid{grid-template-columns:1fr 1fr}.x2q .cell{padding:12px}}
</style>"""


def html(card, names, stamp, saved=False):
    s = card["arms"][0]
    compared = len(card["arms"]) == 2
    sim = card["similarity"]
    def cell(label, value, detail, amount, primary=False):
        width = 0 if amount is None else min(100, max(0, float(amount)))
        return (f'<div class="cell {"total" if primary else ""}"><b>{escape(label)}</b>'
                f'<div class="value">{escape(value)}</div>'
                f'<div class="track"><div class="fill" style="width:{width}%"></div></div>'
                f'<div class="sub">{escape(detail)}</div></div>')
    title = "上次核验" if saved else "本次核验"
    score = s["score"]
    parts = card.get("question_coverage")
    banner = ""
    if parts:
        css = "incomplete" if parts["hits"] < parts["total"] else "other"
        banner = f'<div class="{css}">{escape(coverage_text(parts))}</div>'
    output = [STYLE, '<section class="x2q"><div class="head"><b>搜索质量 · '+escape(names[0])+
              '</b><span class="sub">'+title+"　"+escape(stamp[:16].replace("T"," "))+' UTC</span></div>',
              banner, '<div class="grid">',
              cell("已答内容得分" if parts else "综合得分", "暂不评分" if score is None else f"{score:g} 分",
                   f"切题且有据 {s['usable']} / {s['total']} 条" if score is not None else "缺少可判定的结果",score,True)]
    for field, label, note in [("precision","切题率","相关"), ("reliability","证据支持率","有原文支持")]:
        pair = s[field]
        info = f"{note} {pair['hits']} / {pair['total']} 条" if pair["total"] else "没有足够的判定"
        output.append(cell(label, percent(pair), info, pair["percent"]))
    detail = "未启用同题对比" if not compared else "缺少可比条目"
    if sim and sim["total"]:
        detail = f"命中 {sim['hits']} / {sim['total']} 个对照{card['unit']}"
    output.append(cell("相似度",percent(sim) if sim and sim["total"] else ("未对比" if not compared else "暂缺"),
                       detail,sim and sim["percent"]))
    note = "待核不等于错误。" if s["unresolved"] else ""
    if s["total"] and s["precision"]["hits"] == s["total"] and score is not None:
        note += "全部切题，所以总分与证据支持率相同。"
    note += "分数只评价已给出的内容。"
    if card.get("gaps"):
        note += f"检索另列出 {card['gaps']} 个未解决问题。"
    coverage = card.get("business_count")
    goal = f'<div><b>{escape(business_count_text(coverage))}</b></div>' if coverage else ""
    output.append('</div><div class="foot">'+goal+escape(takeaway(s))+' <span class="sub">'+escape(note)+'</span></div>')
    if compared:
        output.append('<div class="other">'+escape(lines(card,names)[2])+'　'+escape(takeaway(card["arms"][1]))+'</div>')
    return "".join(output) + "</section>"

