import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib.resources import files
from urllib.parse import urlsplit

from .clean import domain, normalize_url
from .http import ProviderError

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

    def search_web(self, query, limit, *, days=None, exclude_domains=(), include_domains=()):
        payload = {"query": query[:400], "max_results": max(1, min(20, limit)), "search_depth": "basic",
                   "include_usage": True}
        if days:
            payload["time_range"] = {7: "week", 30: "month", 90: "year"}[days]
        if include_domains:
            payload["include_domains"] = list(include_domains)[:40]
        elif exclude_domains:
            payload["exclude_domains"] = list(exclude_domains)[:40]
        data = self.http.json("tavily", "POST", f"{TAVILY}/search", headers=self.headers, json=payload)
        return self._pages(data.get("results"), "content")

    def extract_page(self, urls):
        data = self.http.json("tavily", "POST", f"{TAVILY}/extract", headers=self.headers,
                              json={"urls": list(urls)[:20], "extract_depth": "basic", "format": "markdown",
                                    "include_usage": True})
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


class ExternalSearch:
    def __init__(self, http, provider, connection):
        self.http = http
        self.provider = provider
        self.connection = connection
        self.models = None
        self.upstream_unavailable = False
        from ..desktop_link import MARKER
        self.desktop = provider in ("vane", "searxng") and connection == MARKER
        if self.desktop:
            self.models = {"managed": True}

    def endpoint(self, path):
        try:
            parts = urlsplit(self.connection)
            if not normalize_url(self.connection) or parts.query or parts.fragment:
                raise ValueError
        except ValueError:
            raise ProviderError(self.provider, "invalid_configuration", "Configure a valid service base URL.") from None
        return self.connection.rstrip("/") + path

    def contents(self, urls):
        data = self.http.json("exa", "POST", "https://api.exa.ai/contents",
                              headers={"x-api-key": self.connection}, json={"urls": urls, "text": True})
        return Tavily._pages(self.rows(data, "results"), "text")

    def vane_models(self):
        if self.models is not None:
            return self.models
        data = self.http.json("vane", "GET", self.endpoint("/api/providers"))
        models = {}
        for provider in self.rows(data, "providers"):
            if not isinstance(provider, dict) or not provider.get("id"):
                continue
            for field in ("chatModel", "embeddingModel"):
                for model in self.rows(provider, field + "s"):
                    if isinstance(model, dict) and model.get("key"):
                        models.setdefault(field, {"providerId": provider["id"], "key": model["key"]})
        if len(models) != 2:
            raise ProviderError("vane", "invalid_configuration", "Configure a chat and embedding model in Vane.")
        self.models = models
        return models

    def rows(self, data, field):
        rows = data.get(field, [])
        if not isinstance(rows, list):
            raise ProviderError(self.provider, "invalid_provider_data", f"{self.provider}: expected a list of results.")
        return rows

    def search_web(self, query, limit, *, days=None, exclude_domains=(), include_domains=()):
        limit = max(1, min(20, limit))
        if self.desktop:
            from ..desktop_link import link
            rows = self.http.budget.perform(
                self.provider, lambda: link.request(self.provider, query, limit, days),
                operation=self.provider + "_search")
            pages = Tavily._pages(rows, "content")
        elif self.provider == "exa":
            payload = {"query": query, "numResults": limit, "type": "auto"}
            if days:
                payload["startPublishedDate"] = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
            if include_domains:
                payload["includeDomains"] = list(include_domains)
            elif exclude_domains:
                payload["excludeDomains"] = list(exclude_domains)
            data = self.http.json("exa", "POST", "https://api.exa.ai/search",
                                  headers={"x-api-key": self.connection}, json=payload)
            pages = Tavily._pages(self.rows(data, "results"), "text")
        elif self.provider == "brave":
            params = {"q": query[:400], "count": limit}
            if days:
                params["freshness"] = {7: "pw", 30: "pm", 90: "py"}[days]
            data = self.http.json("brave", "GET", "https://api.search.brave.com/res/v1/web/search",
                                  headers={"X-Subscription-Token": self.connection}, params=params)
            web = data.get("web") or {}
            if not isinstance(web, dict):
                raise ProviderError("brave", "invalid_provider_data", "Expected web results.")
            pages = Tavily._pages(self.rows(web, "results"), "description")
        elif self.provider == "searxng":
            params = {"q": query, "format": "json", "categories": "general"}
            if days:
                params["time_range"] = {7: "week", 30: "month", 90: "year"}[days]
            data = self.http.json("searxng", "GET", self.endpoint("/search"), params=params)
            pages = Tavily._pages(self.rows(data, "results"), "content")
            self.upstream_unavailable = bool(not pages and data.get("unresponsive_engines"))
        else:
            dated_query = f"{query} (published within the last {days} days)" if days else query
            payload = {**self.vane_models(), "query": dated_query, "sources": ["web"],
                       "optimizationMode": "speed", "stream": False, "history": []}
            data = self.http.json("vane", "POST", self.endpoint("/api/search"), json=payload, timeout=90)
            rows = []
            for row in self.rows(data, "sources"):
                if isinstance(row, dict) and isinstance(row.get("metadata"), dict):
                    rows.append({**row["metadata"], "content": row.get("content")})
            pages = Tavily._pages(rows, "content")
        return [page for page in pages if not any(domain(page.url) == host or
                domain(page.url).endswith("." + host) for host in exclude_domains)][:limit]
