import json
from dataclasses import dataclass
from importlib.resources import files

from .clean import normalize_url

TAVILY = "https://api.tavily.com"


@dataclass
class Page:
    url: str
    title: str = ""
    text: str = ""
    summary: str = ""
    failed: bool = False


def queries(country, industry, business_type, pass_number=0):
    resource = files("x2_research.templates").joinpath("queries.json")
    catalog = json.loads(resource.read_text(encoding="utf-8"))
    location, patterns = catalog.get(country, (country, []))
    english = [
        f"{industry} {location} {business_type if business_type != 'all' else 'distributor dealer'}",
        f"{industry} {location} authorized retailers brand dealers",
        f"{industry} {location} wholesale specialist shop",
    ]
    if pass_number:
        angles = (
            ("authorized reseller store locator", "hobby shop FPV components"),
            ("trade supplier wholesale catalog", "racing drone parts retailer"),
            ("brand dealers official stockists", "cinematic FPV specialist shop"),
            ("distribution partner dealer network", "FPV racing community shops"),
        )
        first, second = angles[(pass_number - 1) % len(angles)]
        english[1:] = [f"{industry} {location} {business_type if business_type != 'all' else ''} {angle}".strip()
                       for angle in (first, second)]
    localized = patterns[:2]
    if pass_number and len(patterns) > 2:
        alternatives = patterns[2:]
        start = 2 * (pass_number - 1)
        localized = [alternatives[(start + index) % len(alternatives)] for index in range(2)]
    return [pattern.format(industry=industry) for pattern in localized] + english


class Tavily:
    def __init__(self, http, key):
        self.http = http
        self.headers = {"Authorization": f"Bearer {key}"}

    def search_web(self, query, limit, *, days=None, exclude_domains=()):
        payload = {"query": query[:400], "max_results": max(1, min(20, limit)), "search_depth": "basic"}
        if days:
            payload["time_range"] = {7: "week", 30: "month", 90: "year"}[days]
        if exclude_domains:
            payload["exclude_domains"] = list(exclude_domains)[:40]
        data = self.http.json("tavily", "POST", f"{TAVILY}/search", headers=self.headers, json=payload)
        return self._pages(data.get("results"), "content")

    def extract_page(self, urls):
        data = self.http.json("tavily", "POST", f"{TAVILY}/extract", headers=self.headers,
                              json={"urls": list(urls)[:20], "extract_depth": "basic", "format": "markdown"})
        return self._pages(data.get("results"), "raw_content") + self._pages(
            data.get("failed_results"), "error", failed=True)

    @staticmethod
    def _pages(rows, field, failed=False):
        pages = []
        for row in rows or []:
            if isinstance(row, dict) and (url := normalize_url(row.get("url"))):
                body = str(row.get(field) or "")[:20000]
                pages.append(Page(url, str(row.get("title") or "")[:500], "" if failed else body,
                                  body[:500] if not failed else "", failed))
        return pages
