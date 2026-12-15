import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
import respx

from x2_research import research_business
from x2_research.core.llm import Gemini
from x2_research.history import load_history
from x2_research.providers.hunter import verifier_status
from x2_research.schemas import BusinessRequest, utcnow


@pytest.mark.parametrize(("raw", "expected"), [
    ({"status": "valid"}, "verified"), ({"status": "valid", "accept_all": True}, "catch_all"),
    ({"status": "accept_all"}, "catch_all"), ({"status": "unknown"}, "unknown"),
    ({"result": "undeliverable"}, "invalid"), ({"status": "webmail"}, "risky"),
])
def test_hunter_status(raw, expected):
    assert verifier_status(raw) == expected


@respx.mock
def test_live_business_with_fixture_endpoints(monkeypatch):
    for name in ("TAVILY_API_KEY", "GEMINI_API_KEY", "HUNTER_API_KEY"):
        monkeypatch.setenv(name, f"fictional-{name}-fixture")
    hosts = ["a.example", "b.example", "c.example"]
    update_date = (utcnow().date() - timedelta(days=2)).isoformat()
    update_quote = f"{update_date} · New FPV showroom opened."
    respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(200, json={
        "results": [{"url": f"https://{host}/?utm_source=fixture"} for host in hosts]}))

    def extract(request):
        return httpx.Response(200, json={"results": [
            {"url": url, "raw_content": "FPV dealer in Japan, 4 stores. ExampleBrand. " +
             (update_quote if url == "https://a.example/news" else "") +
             (" [Updates](/news)" if url == "https://a.example/" else "") +
             ("Sales at sales@a.example, owner@a.example" if "a.example" in url else "")}
            for url in json.loads(request.content)["urls"]]})
    respx.post("https://api.tavily.com/extract").mock(side_effect=extract)

    batches = []

    def identify(self, text, prompt, model, **kw):
        candidates = json.loads(text)["candidates"]
        batches.append([candidate["hostname"] for candidate in candidates])
        return model(candidates=[{
            "hostname": material["hostname"], "eligible": True,
            "name": "FPV Shop LLC" if material["hostname"] != "c.example" else "株式会社 FPV Tokyo",
            "business_type": "dealer", "brands": ["ExampleBrand", "Invented Brand"],
            "eligibility_evidence": [{"quote": "FPV dealer in Japan", "source_url": material["pages"][0]["url"]}],
            "size_evidence": [{"metric": "stores", "count": 4, "quote": "4 stores.",
                               "source_url": material["pages"][0]["url"]}],
            "activity": {"published_on": update_date, "quote": update_quote, "source_url": "https://a.example/news"},
        } for material in candidates])
    monkeypatch.setattr(Gemini, "structured", identify)
    search = respx.get("https://api.hunter.io/v2/domain-search").mock(return_value=httpx.Response(
        200, json={"data": {"emails": [{"value": "someone@c.example"}, {"value": "info@c.example",
                                      "sources": [{"uri": "https://c.example/contact"}]}]}}))
    verify = respx.get("https://api.hunter.io/v2/email-verifier").mock(return_value=httpx.Response(
        200, json={"data": {"status": "valid", "accept_all": True}}))
    updates = {}
    result = research_business({"country": "JP", "limit": 3}, candidates=lambda event: updates.update({event.key: event}))
    assert result.status == "partial" and not result.is_mock
    assert len(result.items) == 2
    assert batches == [hosts]
    assert {host: (event.outcome, event.reason) for host, event in updates.items()} == {
        "a.example": ("kept", "passed_checks"), "b.example": ("excluded", "duplicate"),
        "c.example": ("kept", "passed_checks"),
    }
    assert result.stats["candidate_states"] == {"kept": 2, "excluded": 1}
    assert result.stats["candidate_reasons"] == {"duplicate": 1}
    assert search.call_count == 1 and verify.call_count == 2
    assert {r.email for r in result.items} == {"sales@a.example", "info@c.example"}
    calls = {entry.action for entry in result._trace if entry.provider}
    assert {"tavily_search", "tavily_extract", "hunter_lookup", "hunter_verify"} <= calls
    assert all(row.email_status == "catch_all" and row.size_level == "medium" for row in result.items)
    assert all(row.brands == ["ExampleBrand"] for row in result.items)
    activity = json.loads((Path(result.output_dir) / "dealer_activity.json").read_text(encoding="utf-8"))
    company = next(row for row in result.items if row.website == "https://a.example/")
    assert activity["items"] == [{
        "company_id": str(company.company_id), "published_on": update_date, "quote": update_quote,
        "source_url": "https://a.example/news",
    }]


@respx.mock
def test_empty_business_has_no_invented_results(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "fictional-tavily-fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-gemini-fixture")
    respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(200, json={"results": []}))
    result = research_business({"country": "JP", "limit": 2})
    assert result.status == "failed" and result.items == [] and not result.is_mock
    assert result.errors[0].code == "no_results"


@respx.mock
def test_candidates_outside_review_limit_are_not_marked_rejected(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "fictional-tavily-fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-gemini-fixture")
    respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(200, json={
        "results": [{"url": f"https://{site}.example/"} for site in ("a", "b", "c", "d")],
    }))
    respx.post("https://api.tavily.com/extract").mock(return_value=httpx.Response(200, json={"results": []}))
    updates = {}
    research_business({"limit": 1}, candidates=lambda event: updates.update({event.key: event}))
    candidate = updates["d.example"]
    assert (candidate.outcome, candidate.reason, candidate.rank, candidate.review_limit) == (
        "pending", "candidate_limit", 4, 3,
    )


@respx.mock
def test_live_dealers_reuse_approved_records_and_skip_recent_rejections(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "fictional-tavily-fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-gemini-fixture")
    search = respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(200, json={
        "results": [{"url": f"https://{host}.example/"} for host in ("reject", "approved")],
    }))
    extract = respx.post("https://api.tavily.com/extract").mock(side_effect=lambda request: httpx.Response(200, json={
        "results": [{"url": url, "raw_content": "FPV dealer operating in Japan"}
                    for url in json.loads(request.content)["urls"]],
    }))

    def identify(self, text, prompt, model, **kwargs):
        return model(candidates=[
            {"hostname": "reject.example", "eligible": False, "rejection_reason": "not_a_seller"},
            {"hostname": "approved.example", "eligible": True, "name": "Approved FPV", "business_type": "dealer",
             "eligibility_evidence": [{"quote": "FPV dealer operating in Japan", "source_url": "https://approved.example/"}]},
        ])

    monkeypatch.setattr(Gemini, "structured", identify)
    request = BusinessRequest(limit=1, find_email=False)
    first = research_business(request)
    assert first.status == "success"
    assert "dealer_candidates.json" in first._manifest.files
    seen_search, seen_extract = search.call_count, extract.call_count
    second = research_business(request)
    assert second.items == first.items and second.stats["reused_dealers"] == 1
    assert second.stats["provider_attempts"] == {}
    assert search.call_count == seen_search and extract.call_count == seen_extract
    third = research_business(request.model_copy(update={"only_new": True}))
    assert third.stats["candidate_reasons"]["cached_rejection"] == 1
    assert third.stats["discovery_outcome"] == "no_new_results"
    assert search.call_count > seen_search and extract.call_count == seen_extract
    history = load_history(Path(first.output_dir).parent, request, False, utcnow() + timedelta(days=2))
    assert "reject.example" not in history.recent_rejections
