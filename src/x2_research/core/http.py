import json
import logging
import time
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx

from ..schemas import JobError

OPERATIONS = {
    ("tavily", "/search"): "tavily_search",
    ("tavily", "/extract"): "tavily_extract",
    ("brave", "/res/v1/web/search"): "brave_search",
    ("exa", "/contents"): "exa_contents",
    ("exa", "/search"): "exa_search",
    ("searxng", "/search"): "searxng_search",
    ("vane", "/api/providers"): "vane_models",
    ("vane", "/api/search"): "vane_search",
    ("deepseek", "/chat/completions"): "deepseek_text",
    ("youtube", "/youtube/v3/search"): "youtube_search",
    ("youtube", "/youtube/v3/videos"): "youtube_details",
    ("hunter", "/v2/domain-search"): "hunter_lookup",
    ("hunter", "/v2/email-verifier"): "hunter_verify",
    ("hunter", "/v2/account"): "hunter_account",
}

# Request URLs from some Google endpoints can contain credentials.
for namespace in ("httpx", "httpcore", "google_genai", "google.genai", "dotenv.main"):
    logging.getLogger(namespace).addHandler(logging.NullHandler())
    logging.getLogger(namespace).propagate = False


class ProviderError(Exception):
    def __init__(self, provider, code, message):
        self.detail = JobError(provider=provider, code=code, message=message)
        super().__init__(message)


def status_error(provider, status):
    if status in (401, 403):
        return ProviderError(provider, "authorization", f"{provider}: check API key, quota or permissions (HTTP {status}).")
    if status == 429:
        return ProviderError(provider, "rate_limited", f"{provider}: rate limit or quota exhausted (HTTP 429).")
    return ProviderError(provider, "http_error", f"{provider}: HTTP {status}.")


def retry_after(header):
    if not header:
        return None
    try:
        return max(0.0, float(header))
    except ValueError:
        try:
            date = parsedate_to_datetime(header)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            return max(0.0, (date - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return None


class Budget:
    def __init__(self, maximum=400, sleep=time.sleep, trace=None):
        self.maximum = maximum
        self.attempts = Counter()
        self.sleep = sleep
        self.blocked = {}
        self.trace = trace

    def perform(self, provider, action, *, operation="request"):
        if provider in self.blocked:
            raise self.blocked[provider]
        for attempt in range(3):
            if self.attempts.total() >= self.maximum:
                raise ProviderError(provider, "request_limit", "Job request limit reached.")
            self.attempts[provider] += 1
            entry = self.trace.add(operation, provider=provider, status="running") if self.trace else None
            try:
                response = action()
            except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                delay = None
                status = None
                if isinstance(exc, httpx.HTTPStatusError):
                    status = exc.response.status_code
                    problem = status_error(provider, status)
                    retry = status == 429 or 500 <= status < 600
                    delay = retry_after(exc.response.headers.get("Retry-After"))
                    if status in (401, 403):
                        self.blocked[provider] = problem
                else:
                    retry = True
                    code = "timeout" if isinstance(exc, httpx.TimeoutException) else "network_error"
                    problem = ProviderError(provider, code, f"{provider}: {code.replace('_', ' ')}.")
                retry = retry and attempt < 2 and (delay is None or delay <= 30)
                if entry:
                    self.trace.finish(entry, "retry" if retry else "failed", status)
                if not retry:
                    if problem.detail.code == "rate_limited":
                        self.blocked[provider] = problem
                    raise problem from None
                self.sleep(delay if delay is not None else 0.5 * 2 ** attempt)
            else:
                if entry:
                    self.trace.finish(entry, "success", getattr(response, "status_code", None))
                return response


class HTTP:
    def __init__(self, budget, client=None):
        self.budget = budget
        self.client = client or httpx.Client(timeout=httpx.Timeout(60, connect=10))
        self.owned = client is None

    def close(self):
        if self.owned:
            self.client.close()

    def json(self, provider, method, url, **kwargs):
        def request():
            response = self.client.request(method, url, **kwargs)
            response.raise_for_status()
            return response

        operation = OPERATIONS.get((provider, urlsplit(url).path), "request")
        response = self.budget.perform(provider, request, operation=operation)
        try:
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError
            return result
        except (ValueError, UnicodeError, json.JSONDecodeError):
            raise ProviderError(provider, "invalid_json", f"{provider}: expected a JSON object.") from None
