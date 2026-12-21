import json
from pathlib import Path

import httpx
import pytest
import respx
from pydantic import ValidationError

from x2_research import SearchRequest, run_research
from x2_research.core.llm import Gemini
from x2_research.workflows.general import SearchResult, passages


def test_mock_and_validation(tmp_path):
    with pytest.raises(ValidationError):
        SearchRequest(question=" ")
    result = run_research(SearchRequest(question="example"), mock=True, output_dir=tmp_path)
    saved = SearchResult.model_validate_json((Path(result.output_dir) / "answer.json").read_bytes())
    assert saved.is_mock and saved.status == "success" and saved.answer.endswith("[1]")
    assert "output_dir" not in saved.payload()
    assert any("target" in block for block in passages("a " * 8500 + "target", "target"))


@respx.mock
def test_replan_verify_and_fallback(monkeypatch):
    for key in ("GEMINI_API_KEY", "TAVILY_API_KEY", "EXA_API_KEY"):
        monkeypatch.setenv(key, "fictional-" + key)
    urls = ["https://one.example/", "https://two.example/"]
    search = respx.post("https://api.tavily.com/search").mock(side_effect=[
        httpx.Response(200, json={"results": [{"url": "https://sub.blocked.example/"},
                                              {"url": url, "content": "snippet only"}]}) for url in urls])
    respx.post("https://api.exa.ai/search").respond(200, json={"results": []})
    respx.post("https://api.tavily.com/extract").respond(200, json={"results": []})

    def read(request):
        target, = json.loads(request.content)["urls"]
        assert target in urls
        return httpx.Response(200, json={"results": [{"url": target, "text": "source " + target}]})

    respx.post("https://api.exa.ai/contents").mock(side_effect=read)

    def structured(self, text, prompt, model, **opts):
        data = json.loads(text)
        if model.__name__ == "SearchPlan":
            return model(queries=["first", "FIRST"])
        if model.__name__ == "Review":
            size = len(data["pages"])
            findings = [{"text": "fact " + str(i), "citations": [{"page": i, "quote": "source " + url}]}
                        for i, url in enumerate(urls[:size], 1)]
            if size == 1:
                for page, quote in [(1, "snippet only"), (0, "source"), (99, "source")]:
                    findings.append({"text": "fabricated", "citations": [{"page": page, "quote": quote}]})
            return model(findings=findings, gaps=[], next_queries=[])
        if model.__name__ == "Synthesis":
            return model(parts=[dict(text=f["text"], evidence_ids=[f["id"]]) for f in data["evidence"]])
        assert all(f["text"] != "fabricated" for f in data["findings"])
        if len(data["findings"]) == 1:
            return model(supported_ids=[], gaps=["missing second source"], next_queries=["follow up"])
        return model(supported_ids=[1, 2], gaps=[], next_queries=[])

    monkeypatch.setattr(Gemini, "structured", structured)
    result = run_research(SearchRequest(question="compare", blocked_domains=["blocked.example"]))
    assert result.status == "success" and result.stats["rounds"] == 2
    assert json.loads(search.calls[1].request.content)["query"] == "follow up"
    assert result.answer == "fact 1 [1]\n\nfact 2 [2]"
    assert [s.reader for s in result.sources] == ["exa", "exa"]
    assert result.stats["rejected"] == 4


@respx.mock
def test_no_unverified_answer_on_exhaustion(monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", "fictional-exa")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fictional-deepseek")
    respx.post("https://api.deepseek.com/chat/completions").respond(
        200, json={"choices": [{"message": {"content": '{"queries":["example"]}'}}]})
    result = run_research(SearchRequest(question="example", max_calls=1))
    assert result.status == "failed" and not result.answer
    assert result.stats["stop"] == "call_limit"
    assert result.stats["provider_attempts"] == {"deepseek": 1}


def test_search_web_form():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_file(str(Path(__file__).parents[1] / "app.py"), default_timeout=15).run()
    app.radio(key="section").set_value("search").run()
    app.text_area(key="question").set_value("test")
    next(b for b in app.button if b.label == "联网查询").click().run()
    assert not app.exception and app.session_state["search-answer"].is_mock


@respx.mock
def test_exa_only_with_degraded_searxng(monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", "example-credential")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setenv("SEARXNG_URL", "http://localhost:8888")
    local = respx.get("http://localhost:8888/search").respond(
        200, json={"results": [], "unresponsive_engines": [["engine", "CAPTCHA"]]})
    respx.post("https://api.exa.ai/search").respond(
        200, json={"results": [{"url": "https://docs.example/"}]})
    respx.post("https://api.exa.ai/contents").respond(
        200, json={"results": [{"url": "https://docs.example/", "text": "one verified quote"}]})

    def structured(self, text, prompt, model, **kwargs):
        if model.__name__ == "SearchPlan":
            return model(queries=["abc", "def"])
        if model.__name__ == "Review":
            return model(findings=[dict(text="one statement", citations=[dict(page=1, quote="verified quote")])],
                         next_queries=[], gaps=[])
        return model(supported_ids=[1], gaps=["remaining question"], next_queries=[])

    monkeypatch.setattr(Gemini, "structured", structured)
    result = run_research(SearchRequest(question="abc", rounds=1))
    assert local.call_count == 1 and result.stats["searxng_status"] == "upstream_unavailable"
    assert result.status == "partial" and result.gaps == ["remaining question"]
    assert result.sources[0].reader == "exa"
    assert result.answer == "one statement [1]"
