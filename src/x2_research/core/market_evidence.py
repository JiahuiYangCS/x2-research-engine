"""Anchor a requested merchant market in the seller's quoted text before model review."""
import re

from ..countries import MARKETS

ALIASES = {
    "US": ("United States", "美国", "美國", "USA", "U.S.", "U.S.A.", "American"),
    "GB": ("United Kingdom", "英国", "UK", "U.K.", "Great Britain", "England", "Scotland", "Wales"),
    "JP": ("Japan", "日本", "東京都", "大阪府", "Tokyo", "Osaka"),
    "DE": ("Germany", "德国", "Deutschland"),
    "ES": ("Spain", "西班牙", "España"),
    "KR": ("South Korea", "韩国", "대한민국"),
    "IT": ("Italy", "意大利", "Italia"),
}
US_STATE = re.compile(
    r"\b(?:Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Hawaii|Idaho|"
    r"Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|"
    r"Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|"
    r"North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|"
    r"South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming)\b", re.I)
US_ADDRESS = re.compile(r"\b(?:A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|"
                        r"N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY])\b(?=,?\s+\d{5}\b|$)")
US_NAME = r"(?:the\s+)?(?:United States(?: of America)?|U\.?S\.?A?\.?|America)(?![a-z])"
US_NON_SALES = re.compile(
    r"\b(?:made|manufactured|designed|assembled|produced|built)\s+in\s+" + US_NAME +
    r"|\b" + US_NAME + r"[- ](?:made|manufactured|designed|assembled)\b"
    r"|\b(?:do not|don't|cannot|can't|not available to|not available in)\s+(?:(?:ship|deliver|sell)\s+to\s+)?" + US_NAME +
    r"|美国(?:制造|生产|设计|组装)|(?:不支持|不向|不配送至)美国", re.I)


def requested_markets(question):
    current = question.partition("\n\n")[0]
    markets = set()
    for code, names in MARKETS.items():
        for name in ALIASES.get(code, names):
            pattern = re.escape(name)
            if name.isascii():
                pattern = r"(?<![A-Za-z])" + pattern + r"(?![A-Za-z])"
            if re.search(pattern, current, re.I):
                markets.add(code)
    if re.search(r"\bUS\b", current):
        markets.add("US")
    return markets


def anchored(text, markets):
    if not markets:
        return True
    if "US" in markets:
        # Origin and an explicit exclusion do not establish the seller's market.
        text = US_NON_SALES.sub("", text)
        text = re.sub(r"(?i:\b(?:contact|about|follow|join|visit|email|call|find|message|support|with|reach|help|tell|shop)\s+us\b)", "", text)
        if US_STATE.search(text) or US_ADDRESS.search(text) or re.search(r"\bUS\b", text):
            return True
    return bool(requested_markets(text.replace("\n", " ")) & markets)


def market_spans(body, markets):
    """Surface verbatim market and shipping references that may occur after the menu."""
    if not markets:
        return []
    blocks = [body[i:i+400] for i in range(0, len(body), 350)]
    matches = [block for block in blocks if anchored(block, markets)]
    def rank(block):
        return (bool(re.search(r"located|headquarters|based in|address|warehouse|our store|ship|sales?|deliver|发货|地址", block, re.I)),
                bool(re.search(r"[A-Z]{2}\s+\d{5}", block)), -block.count("]("))
    return sorted(matches, key=rank, reverse=True)[:2]
