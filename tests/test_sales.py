import json
from pathlib import Path

import httpx
import pytest
import respx
from pydantic import ValidationError

from x2_research import run_research
from x2_research.core.llm import Gemini
from x2_research.schemas import SalesAgent


@respx.mock
def test_replan_with_evidence_and_blocked_domains(monkeypatch):
    for name in ("TAVILY_API_KEY", "GEMINI_API_KEY", "BRAVE_API_KEY"):
        monkeypatch.setenv(name, "fixture-" + name)
    inputs = []

    def structured(self, text, prompt, model, **kw):
        data = json.loads(text)
        if model.__name__ == "SearchPlan":
            inputs.append(data)
            return model(queries=["shops" if len(inputs) == 1 else "Madrid stockists"])
        host = data["candidates"][0]["hostname"]
        url = f"https://{host}/"
        return model(candidates=[dict(hostname=host, eligible=True, name=host, business_type="dealer",
            eligibility_evidence=[
                dict(supports="sales", source_url=url, quote="FPV store"),
                dict(supports="market", source_url=url, quote="Madrid" if host == "good.example" else "invented")
            ])])

    monkeypatch.setattr(Gemini, "structured", structured)
    respx.post("https://api.tavily.com/search").respond(200, json={"results": [{"url": "https://sub.bad.example/"}]})
    brave = respx.get("https://api.search.brave.com/res/v1/web/search").mock(side_effect=[
        httpx.Response(200, json={"web": {"results": [{"url": f"https://{host}/"}]}})
        for host in ("weak.example", "good.example")
    ])

    def extract(request):
        urls = json.loads(request.content)["urls"]
        assert all("bad.example" not in url for url in urls)
        return httpx.Response(200, json={"results": [
            {"url": url, "raw_content": "FPV store Madrid"} for url in urls]})

    respx.post("https://api.tavily.com/extract").mock(side_effect=extract)
    result = run_research(dict(task_type="business", country="ES", limit=1, find_email=False,
                               agent=dict(goal="FPV shops", blocked_domains=["bad.example"])))
    assert inputs[1]["rejections"] == {"missing_market_evidence": 1}
    assert brave.calls[1].request.url.params["q"] == "Madrid stockists"
    assert result.stats["agent_stop"] == "target_reached"
    assert result.items[0].website == "https://good.example/"
    data = json.loads((Path(result.output_dir) / "sales_evidence.json").read_text())
    assert data["items"][0]["round"] == 2
    assert data["items"][0]["discovered_by"] == ["brave"]
    assert len(data["items"][0]["citations"]) == 2


@respx.mock
def test_agent_budget_counts_model_requests(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-secret")
    monkeypatch.setenv("TAVILY_API_KEY", "fake-tavily")
    respx.post("https://api.deepseek.com/chat/completions").respond(
        200, json={"choices": [{"message": {"content": '{"queries":["example"]}'}}]})
    result = run_research(dict(task_type="business", agent=dict(goal="FPV shops", max_calls=1)))
    assert result.stats["provider_attempts"] == {"deepseek": 1}
    assert result.stats["agent_stop"] == "call_limit"
    assert result.status == "failed"


@pytest.mark.parametrize("invalid", [{"goal": " "}, {"rounds": 5}, {"max_calls": 0},
                                     {"allowed_domains": ["https://example.org/path"]}])
def test_agent_limits(invalid):
    with pytest.raises(ValidationError):
        SalesAgent.model_validate({"goal": "find shops", **invalid})
