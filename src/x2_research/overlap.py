"""Compare named dealer leads, independently of factual verification."""
import json
import re
import unicodedata

from pydantic import BaseModel, Field

from .core.context import ResearchContext
from .schemas import utcnow


class Merchants(BaseModel):
    names: list[str] = Field(max_length=500)


def is_dealer_query(question):
    return bool(re.search(r"经销|分销|零售商|商户|店铺|商家|渠道商|代理商|供应商|门店|"
                          r"\b(dealers?|retailers?|distributors?|resellers?|shops?|stores?|business)\b",
                          question, re.I))


def merchant_key(name):
    text = unicodedata.normalize("NFKC", name).casefold().strip()
    text = re.sub(r"^(?:https?://)?(?:www\.)?", "", text)
    text = re.sub(r"\.(?:com|net|org|us)/?$", "", text)
    key = re.sub(r"[\W_]+", "", text)
    # HDZero links Five33 to flyfive33.com. iFlight and VAS link both
    # Excel Drones LLC and Excel RC to excelrc.com.
    return {"flyfive33": "five33", "exceldrones": "excelrc", "exceldronesllc": "excelrc"}.get(key, key)


def index_names(names, units):
    index = {}
    for raw in names:
        name = raw.strip()
        key = merchant_key(name)
        if not key:
            continue
        rows = [i for i, u in enumerate(units, 1) if name.casefold() in u.text.casefold()]
        if not rows:
            raise ValueError("untraceable merchant")
        item = index.setdefault(key, {"name": name, "variants": [], "rows": []})
        if name not in item["variants"]:
            item["variants"].append(name)
        item["rows"] = sorted(set(item["rows"] + rows))
    return index


def compare_names(left, right):
    common = sorted(left.keys() & right.keys())
    return {
        "x2_total": len(left), "reference_total": len(right), "matched": len(common),
        "reference_coverage": len(common)/len(right) if right else None,
        "shared": [{"x2": left[k], "reference": right[k]} for k in common],
        "reference_only": [right[k] for k in sorted(right.keys()-left.keys())],
        "x2_only": [left[k] for k in sorted(left.keys()-right.keys())],
    }


def extract_merchants(question, units, settings):
    ctx = ResearchContext(settings, utcnow())
    try:
        names = []
        for start in range(0, len(units), 12):
            group = units[start:start+12]
            data = json.dumps({"question": question, "answer": [u.text for u in group]}, ensure_ascii=False)
            if len(data) > 48000:
                raise ValueError("answer too long")
            result = ctx.text_model.structured(settings.redact(data), (
                "Extract ALL named dealer, retailer, distributor or shop candidates mentioned in answer. "
                "Copy each merchant's name verbatim as a contiguous substring, retaining spelling and spaces. "
                "Read every list to the end, including examples and secondary directories. Include each spelling "
                "once. Do not extract a directory, brand, author or source unless also listed as a merchant. "
                "Extract named leads regardless of geography or verification. Exclude explicitly rejected leads. "
                "Do not invent names, translate or use names only in question. Return names=[] if none."), Merchants)
            names.extend(result.names)
        return index_names(names, units)
    finally:
        ctx.close()


def dealer_overlap(question, left, right, settings):
    return compare_names(extract_merchants(question, left, settings), extract_merchants(question, right, settings))


def overlap_lines(score, reference):
    n, k = score["reference_total"], score["matched"]
    title = (f"名单相似度 {k/n:.1%} · {reference} 列出 {n} 家，X2 命中 {k} 家，未命中 {n-k} 家。"
             if n else f"{reference} 没有可识别的商家，无法计算名单相似度。")
    return [title, f"X2 共列出 {score['x2_total']} 家，其中另有 {len(score['x2_only'])} 家未出现在对照名单。",
            "共同提到  " + ("、".join(m["reference"]["name"] for m in score["shared"]) or "无"),
            f"仅 {reference} 提到  " + ("、".join(m["name"] for m in score["reference_only"]) or "无"),
            "仅 X2 提到  " + ("、".join(m["name"] for m in score["x2_only"]) or "无"),
            "按回答中提到的商家去重，包含待核线索。名称重合不证明美国所在地、授权关系或联系方式属实。"]
