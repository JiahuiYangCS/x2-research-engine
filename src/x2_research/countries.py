# These markets have localized search templates. Other country codes use English queries.
MARKETS = {
    "JP": ("Japan", "日本"),
    "US": ("United States", "美国"),
    "CA": ("Canada", "加拿大"),
    "DE": ("Germany", "德国"),
    "FR": ("France", "法国"),
    "ES": ("Spain", "西班牙"),
    "KR": ("South Korea", "韩国"),
    "GB": ("United Kingdom", "英国"),
    "IT": ("Italy", "意大利"),
}


def market_label(code, chinese=False):
    return f"{MARKETS[code][int(chinese)]} ({code})"
