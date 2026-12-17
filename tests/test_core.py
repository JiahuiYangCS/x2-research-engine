import json
from types import SimpleNamespace

import httpx
import pytest
import respx
from pydantic import BaseModel, ValidationError

from x2_research.config import Settings
from x2_research.core.clean import normalize_url
from x2_research.core.http import Budget, HTTP, ProviderError
from x2_research.core.llm import Gemini
from x2_research.core.search import Tavily, queries
from x2_research.core.trace import ResearchTrace
from x2_research.schemas import REQUEST, BusinessRequest, ContentRequest


def test_request_validation():
    assert BusinessRequest(country=" jp ").country == "JP"
    for payload in ({"task_type": "oops"}, {"task_type": "business", "limit": 100},
                    {"task_type": "content", "days": 10}, {"task_type": "content", "api_key": "secret"}):
        with pytest.raises(ValidationError):
            REQUEST.validate_python(payload)
    assert ContentRequest().analyze_top == 3


def test_url_and_packaged_queries():
    clean = normalize_url("https://WWW.Example.com/path/?utm_campaign=x&b=2&key=private#top")
    assert clean == normalize_url("https://www.example.com/path?b=2")
    assert normalize_url("https://foo:secret@example.com") is None
    assert any("卸売" in term for term in queries("JP", "FPV drone", "all"))


@respx.mock
def test_tavily_search_and_extract():
    search = respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(
        200, json={"results": [{"url": "https://a.example?a=1&utm_source=x", "title": "A", "content": "snapshot"}]}))
    extract = respx.post("https://api.tavily.com/extract").mock(return_value=httpx.Response(
        200, json={"results": [{"url": "https://a.example/?a=1", "raw_content": "A body"}],
                   "failed_results": [{"url": "https://b.example", "error": "provider details omitted"}]}))
    http = HTTP(Budget())
    tavily = Tavily(http, "fictional-test-key")
    try:
        first, = tavily.search_web("FPV", 8, days=30)
        pages = tavily.extract_page([first.url, "https://b.example/"])
    finally:
        http.close()
    assert first.url == "https://a.example/?a=1"
    assert search.calls.last.request.headers["authorization"] == "Bearer fictional-test-key"
    assert json.loads(search.calls.last.request.content)["time_range"] == "month"
    assert json.loads(extract.calls.last.request.content)["urls"][0] == first.url
    assert pages[0].text == "A body" and pages[1].failed and not pages[1].text


@pytest.mark.parametrize("status, expected_calls, code", [(401, 1, "authorization"), (403, 1, "authorization"),
                                                          (429, 3, "rate_limited"), (503, 3, "http_error")])
@respx.mock
def test_http_status_retry_and_secret_safety(status, expected_calls, code):
    delays = []
    trace = ResearchTrace()
    http = HTTP(Budget(sleep=delays.append, trace=trace))
    route = respx.get("https://a.example/v1", params={"key": "sensitive-example-secret"}).mock(
        return_value=httpx.Response(status, json={"secret": "sensitive-example-secret"}, headers={"Retry-After": "2"}))
    try:
        with pytest.raises(ProviderError) as caught:
            http.json("example", "GET", "https://a.example/v1", params={"key": "sensitive-example-secret"})
    finally:
        http.close()
    assert route.call_count == expected_calls
    assert delays == [2.0] * (expected_calls - 1)
    assert caught.value.detail.code == code
    assert "sensitive-example-secret" not in str(caught.value)
    assert [entry.status for entry in trace.entries] == ["retry"] * (expected_calls - 1) + ["failed"]
    assert all(entry.http_status == status and "sensitive-example-secret" not in entry.model_dump_json()
               for entry in trace.entries)


@respx.mock
def test_timeout_and_non_json():
    route = respx.get("https://a.example/").mock(side_effect=httpx.ReadTimeout)
    http = HTTP(Budget(sleep=lambda delay: None))
    try:
        with pytest.raises(ProviderError, match="timeout"):
            http.json("example", "GET", "https://a.example/")
        assert route.call_count == 3
        route.mock(return_value=httpx.Response(200, text="not JSON"))
        with pytest.raises(ProviderError, match="JSON object"):
            http.json("example", "GET", "https://a.example/")
    finally:
        http.close()


class Answer(BaseModel):
    answer: str


def test_gemini_structured_retry_and_media_part(monkeypatch):
    results = iter(["invalid JSON", '{"answer":"observed"}'])
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(output_text=next(results))

    gemini = Gemini(Settings.load(), Budget())
    monkeypatch.setattr(gemini, "_client", lambda video: SimpleNamespace(interactions=SimpleNamespace(create=create)))
    url = "https://www.youtube.com/watch?v=9hE5-98ZeCg"
    assert gemini.structured("data", "Analyze", Answer, video_url=url).answer == "observed"
    assert len(calls) == 2
    assert calls[0]["input"][1] == {"type": "video", "uri": url}
    assert calls[0]["response_format"]["schema"] == Answer.model_json_schema()
    assert calls[0]["store"] is False


@respx.mock
def test_gemini_actual_sdk_wire_request(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-gemini-fixture-key")
    route = respx.post(url__regex=r"https://generativelanguage.googleapis.com/.*interactions").mock(
        return_value=httpx.Response(403, json={"error": {"code": 403, "message": "synthetic", "status": "PERMISSION_DENIED"}}))
    gemini = Gemini(Settings.load(), Budget())
    try:
        with pytest.raises(ProviderError) as caught:
            gemini.structured("data", "Analyze", Answer, video_url="https://www.youtube.com/watch?v=9hE5-98ZeCg")
    finally:
        gemini.close()
    assert route.called
    assert caught.value.detail.code == "authorization"
    body = json.loads(route.calls.last.request.content)
    assert body["input"][0]["content"][1]["type"] == "video"
    assert body["generation_config"]["max_output_tokens"] == 8192


@respx.mock
def test_gemini_sdk_429_obeys_shared_budget(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-gemini-fixture-key")
    waits = []
    route = respx.post(url__regex=r"https://generativelanguage.googleapis.com/.*interactions").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "1"},
                                    json={"error": {"code": "resource_exhausted", "message": "synthetic"}}))
    budget = Budget(sleep=waits.append)
    gemini = Gemini(Settings.load(), budget)
    try:
        with pytest.raises(ProviderError) as caught:
            gemini.structured("data", "Analyze", Answer)
    finally:
        gemini.close()
    assert caught.value.detail.code == "rate_limited"
    assert route.call_count == budget.attempts["gemini"] == 3
    assert waits == [1, 1]
