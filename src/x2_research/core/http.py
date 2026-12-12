import json
import logging
import time
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from ..schemas import JobError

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
    def __init__(self, maximum=400, sleep=time.sleep):
        self.maximum = maximum
        self.attempts = Counter()
        self.sleep = sleep
        self.blocked = {}

    def perform(self, provider, action):
        if provider in self.blocked:
            raise self.blocked[provider]
        for attempt in range(3):
            if self.attempts.total() >= self.maximum:
                raise ProviderError(provider, "request_limit", "Job request limit reached.")
            self.attempts[provider] += 1
            try:
                return action()
            except (httpx.HTTPStatusError, httpx.TransportError) as exc:
                delay = None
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
                if not retry or attempt == 2 or (delay is not None and delay > 30):
                    if problem.detail.code == "rate_limited":
                        self.blocked[provider] = problem
                    raise problem from None
                self.sleep(delay if delay is not None else 0.5 * 2 ** attempt)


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

        response = self.budget.perform(provider, request)
        try:
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError
            return result
        except (ValueError, UnicodeError, json.JSONDecodeError):
            raise ProviderError(provider, "invalid_json", f"{provider}: expected a JSON object.") from None
