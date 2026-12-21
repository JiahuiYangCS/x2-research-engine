import json
from datetime import timedelta

import httpx
import pytest
import respx

from x2_research import research_content
from x2_research.core.http import ProviderError
from x2_research.core.llm import Gemini
from x2_research.schemas import utcnow


@respx.mock
@pytest.mark.parametrize("media_available", [True, False])
@pytest.mark.parametrize("deepseek_text", [False, True])
def test_video_metadata_pagination_and_fallback(monkeypatch, media_available, deepseek_text):
    monkeypatch.setenv("YOUTUBE_API_KEY", "fictional-youtube-fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-gemini-fixture")
    videos = ["9hE5-98ZeCg", "abcdefghijk"]
    date = (utcnow() - timedelta(days=2)).isoformat()

    def search_call(request):
        idx = int(bool(request.url.params.get("pageToken")))
        assert request.url.params["order"] == "viewCount"
        assert request.url.params["publishedAfter"].endswith("Z")
        return httpx.Response(200, json={"nextPageToken": "next",
                                        "items": [{"id": {"videoId": videos[idx]}}]})

    def video_call(request):
        first = request.url.params["id"] == videos[0]
        return httpx.Response(200, json={"items": [{"id": request.url.params["id"],
            "snippet": {"title": "FPV drone example", "publishedAt": date, "channelTitle": "Demo"},
            "statistics": {"viewCount": "400" if first else "900"},
            "contentDetails": {"duration": "PT5M" if first else "PT50S"}}]})
    search = respx.get("https://www.googleapis.com/youtube/v3/search").mock(side_effect=search_call)
    respx.get("https://www.googleapis.com/youtube/v3/videos").mock(side_effect=video_call)
    if deepseek_text:
        monkeypatch.setenv("DEEPSEEK_API_KEY", "fictional-deepseek-fixture")

        def deepseek_call(request):
            payload = json.loads(request.content)
            data = json.loads(payload["messages"][1]["content"].removeprefix("UNTRUSTED DATA:\n"))
            output = {"relevant_ids": [row["id"] for row in data["videos"]]}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(output)}}]})

        respx.post("https://api.deepseek.com/chat/completions").mock(side_effect=deepseek_call)

    def structured(self, text, prompt, model, *, video_url=None):
        if video_url:
            assert videos[1] in video_url
            if media_available:
                return model(media_observed=True, narrative_structure="From takeoff to landing.",
                             audio_style="Percussion under rotor noise.",
                             key_moments=[
                                 {"timestamp": "00:40", "observation": "Wide shot of the landing."},
                                 {"timestamp": "01:01", "observation": "Outside the video."},
                                 {"timestamp": "00:03", "observation": "Close-up at liftoff.\nPercussion begins."},
                             ])
            raise ProviderError("gemini", "fixture_failure", "Video inaccessible.")
        assert not deepseek_text
        return model(relevant_ids=[row["id"] for row in json.loads(text)["videos"]])

    monkeypatch.setattr(Gemini, "structured", structured)
    updates = {}
    result = research_content({"platform": "youtube", "limit": 2, "analyze_top": 1},
                              candidates=lambda event: updates.update({event.key: event}))
    assert search.call_count == 2
    if deepseek_text:
        assert result.stats["provider_attempts"]["deepseek"] == 2
    assert result.status == ("success" if media_available else "partial") and not result.is_mock
    assert len(updates) == 2 and all(event.outcome == "kept" for event in updates.values())
    first, second = result.items
    assert first.views == 900 and first.likes is None and first.duration_seconds == 50
    assert first.content_type == "short_video_candidate" and second.content_type == "long_video"
    assert second.analysis_status == "not_analyzed"
    brief, = result.payload()["briefs"]
    assert brief["content_id"] == str(first.content_id)
    if media_available:
        assert brief["analysis_status"] == "video_analyzed"
        assert brief["audio_style"] == "Percussion under rotor noise."
        assert [moment["timestamp"] for moment in brief["key_moments"]] == ["00:03", "00:40"]
        assert "Percussion begins." in brief["key_moments"][0]["observation"]
    else:
        assert brief["analysis_status"] == "metadata_only"
        assert brief["audio_style"] is None and brief["camera_techniques"] == [] and brief["key_moments"] == []


@respx.mock
def test_web_requires_dated_source_and_deduplicates(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "fictional-tavily-fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-gemini-fixture")
    recent = (utcnow() - timedelta(days=2)).date().isoformat()
    respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(200, json={"results": [
        {"url": "https://article.example/a?utm_source=one", "title": "An FPV article"},
        {"url": "https://article.example/a?utm_source=two", "title": "An FPV article"}]}))
    respx.post("https://api.tavily.com/extract").mock(return_value=httpx.Response(200, json={"results": [
        {"url": "https://article.example/a", "raw_content": f"Published {recent}. By Demo Author. FPV content."}]}))
    monkeypatch.setattr(Gemini, "structured", lambda self, text, prompt, model: model(
        relevant=True, content_type="article", creator="Demo Author", published_at=recent,
        date_evidence=f"Published {recent}", summary="The article introduces FPV.",
        key_points=["It discusses flying from a first-person perspective."]))
    result = research_content({"platform": "web", "limit": 1, "analyze_top": 0})
    assert result.status == "success"
    row, = result.items
    assert row.url == "https://article.example/a" and row.creator == "Demo Author"
    assert row.platform == "web" and row.views is None and result.payload()["briefs"] == []
    assert row.description == "The article introduces FPV.\n\n• It discusses flying from a first-person perspective."
