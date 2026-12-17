import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
import respx

from x2_research import BusinessRequest, run_research
from x2_research.core.llm import Gemini
from x2_research.history import collection_lock, load_history
from x2_research.providers.youtube import video_url
from x2_research.schemas import ContentRequest, utcnow


@pytest.mark.parametrize(("task", "kind", "id_field"), [
    ("business", "dealer", "company_id"), ("content", "short_video", "content_id"),
])
def test_mock_batches_continue_then_finish_empty(task, kind, id_field):
    filter_name = "business_type" if task == "business" else "content_type"
    request = {"task_type": task, filter_name: kind, "limit": 2, "only_new": True}
    first = run_research(request, mock=True)
    second = run_research(request, mock=True)
    empty = run_research(request, mock=True)

    assert first.status == second.status == empty.status == "success"
    assert len(first.items) == len(second.items) == 2
    assert not {getattr(row, id_field) for row in first.items} & {getattr(row, id_field) for row in second.items}
    assert second.stats["history_runs"] == 1 and second.stats["skipped_seen"] == 2
    assert empty.items == [] and empty.errors == []
    assert empty.stats["discovery_outcome"] == "no_new_results"
    manifest = json.loads((Path(empty.output_dir) / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "success" and manifest["result_count"] == 0


def test_business_scope_normalizes_topic_and_separates_mock_from_live():
    request = {"task_type": "business", "country": "JP", "industry": "ＦＰＶ Drone", "limit": 1}
    run_research(request, mock=True)
    again = run_research({**request, "industry": "fpv  drone", "only_new": True, "limit": 3}, mock=True)
    canada = run_research({**request, "country": "CA", "only_new": True}, mock=True)
    live = run_research({**request, "only_new": True}, mock=False)
    assert again.stats["history_runs"] == 1 and again.stats["skipped_seen"] == 1
    assert canada.stats["history_runs"] == 0
    assert live.status == "failed" and live.stats["history_runs"] == 0
    assert all(error.code == "missing_api_key" for error in live.errors)


def test_parallel_same_collection_does_not_generate_two_new_batches(tmp_path):
    request = BusinessRequest(only_new=True, limit=1)
    root = tmp_path / "OUTPUT"
    with collection_lock(root, request, True):
        busy = run_research(request, mock=True)
    assert busy.status == "failed" and busy.errors[0].code == "collection_busy"
    completed = run_research(request, mock=True)
    assert completed.status == "success" and completed.stats["history_runs"] == 0


@respx.mock
def test_live_youtube_continuation_checks_date_and_skips_previous_before_detail(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "fictional-youtube-fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-gemini-fixture")
    previous, recent = "abcdef00001", "abcdef00002"
    search_orders, requested_ids = [], []
    current_date = (utcnow() - timedelta(days=2)).isoformat()

    def search(request):
        order = request.url.params["order"]
        search_orders.append(order)
        code = recent if order == "date" else previous
        return httpx.Response(200, json={"items": [{"id": {"videoId": code}}]})

    def details(request):
        code = request.url.params["id"]
        requested_ids.append(code)
        return httpx.Response(200, json={"items": [{"id": code, "snippet": {
            "title": "FPV drone", "publishedAt": current_date},
            "contentDetails": {"duration": "PT5M"}, "statistics": {"viewCount": "900"}}]})

    respx.get("https://www.googleapis.com/youtube/v3/search").mock(side_effect=search)
    respx.get("https://www.googleapis.com/youtube/v3/videos").mock(side_effect=details)
    monkeypatch.setattr(Gemini, "structured", lambda self, text, prompt, model:
                        model(relevant_ids=[row["id"] for row in json.loads(text)["videos"]]))
    request = {"task_type": "content", "only_new": True, "limit": 1, "analyze_top": 0}
    first = run_research(request)
    second = run_research(request)

    assert first.items[0].url == video_url(previous)
    assert second.items[0].url == video_url(recent)
    assert search_orders == ["viewCount", "date", "viewCount"]
    assert requested_ids == [previous, recent]
    assert second.stats["skipped_seen"] == 1


@respx.mock
def test_verified_content_overflow_is_delivered_next_without_searching_again(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "fictional-tavily-fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-gemini-fixture")
    recent = (utcnow() - timedelta(days=2)).date().isoformat()
    urls = ["https://article.example/first", "https://article.example/second"]
    search = respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(200, json={
        "results": [{"url": url, "title": url.rsplit("/", 1)[-1]} for url in urls],
    }))
    extract = respx.post("https://api.tavily.com/extract").mock(return_value=httpx.Response(200, json={
        "results": [{"url": url, "raw_content": f"Published {recent}. FPV article."} for url in urls],
    }))
    monkeypatch.setattr(Gemini, "structured", lambda self, text, prompt, model: model(
        relevant=True, content_type="article", published_at=recent, date_evidence=f"Published {recent}",
        summary=f"Summary for {json.loads(text)['title']}",
    ))
    request = ContentRequest(platform="web", limit=1, only_new=True, analyze_top=0)
    first = run_research(request)
    assert [item.url for item in first.items] == urls[:1]
    assert first.stats["queued_content"] == 1
    saved = json.loads((Path(first.output_dir) / "content_queue.json").read_text(encoding="utf-8"))["items"]
    assert [item["url"] for item in saved] == urls[1:]
    assert saved[0]["description"] == "Summary for second"

    api_counts = search.call_count, extract.call_count
    second = run_research(request)
    assert [item.url for item in second.items] == urls[1:]
    assert second.items[0].description == "Summary for second"
    assert second.stats["reused_queued_content"] == 1 and second.stats["queued_content"] == 0
    assert (search.call_count, extract.call_count) == api_counts
    assert "content_queue.json" not in second._manifest.files

    third = run_research(request)
    assert third.items == [] and third.stats["discovery_outcome"] == "no_new_results"
    assert extract.call_count == api_counts[1]



@respx.mock
def test_live_business_rotates_queries_and_avoids_extracting_seen_domains(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "fictional-tavily-fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-gemini-fixture")
    phase = 1
    terms, excluded, extracted = [], [], []

    def search(request):
        payload = json.loads(request.content)
        terms.append(payload["query"])
        excluded.extend(payload.get("exclude_domains", []))
        websites = ["https://first.example/"]
        if phase == 2:
            websites.extend(["https://second.example/", "https://alias.example/"])
        return httpx.Response(200, json={"results": [{"url": url} for url in websites]})

    def extract(request):
        urls = json.loads(request.content)["urls"]
        extracted.extend(urls)
        return httpx.Response(200, json={"results": [
            {"url": url, "raw_content": "FPV dealer operating in Japan."} for url in urls]})

    def model_response(self, text, prompt, model, **kwargs):
        return model(candidates=[{
            "hostname": data["hostname"], "eligible": True,
            "name": "Second FPV" if data["hostname"] == "second.example" else "First FPV",
            "business_type": "dealer",
            "eligibility_evidence": [
                {"quote": "FPV dealer operating in Japan.", "source_url": data["pages"][0]["url"]},
            ],
        } for data in json.loads(text)["candidates"]])

    respx.post("https://api.tavily.com/search").mock(side_effect=search)
    respx.post("https://api.tavily.com/extract").mock(side_effect=extract)
    monkeypatch.setattr(Gemini, "structured", model_response)
    request = {"task_type": "business", "country": "JP", "limit": 2, "only_new": True, "find_email": False}
    first = run_research(request)
    first_terms = terms.copy()
    terms.clear()
    extracted.clear()
    phase = 2
    second = run_research(request)

    assert first.status == second.status == "success"
    assert [row.name for row in first.items] == ["First FPV"]
    assert [row.name for row in second.items] == ["Second FPV"]
    assert "first.example" in excluded
    assert not any("first.example" in url for url in extracted)
    assert len(first_terms) == len(terms) == 5 and first_terms != terms
    assert first_terms[:2] != terms[:2]
    assert second.stats["skipped_seen"] == 2
    assert second.stats["result_count"] == 1


def test_expired_youtube_rows_are_not_used_for_deduplication(tmp_path):
    request = ContentRequest(platform="all", only_new=False, limit=4, analyze_top=0)
    result = run_research(request, mock=True)
    path = Path(result.output_dir)
    for name in ("manifest.json", "content.json"):
        target = path / name
        doc = json.loads(target.read_text(encoding="utf-8"))
        doc["is_mock"] = False
        for row in doc.get("items", []):
            row["collected_at"] = (utcnow() - timedelta(days=31)).isoformat()
        target.write_text(json.dumps(doc), encoding="utf-8")

    history = load_history(tmp_path / "OUTPUT", request, False, utcnow())
    assert history.previous_runs == 1
    assert len(history.urls) == 2
    assert all("/web/" in url for url in history.urls)
