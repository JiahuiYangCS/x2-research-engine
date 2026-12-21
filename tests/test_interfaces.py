import json
from pathlib import Path
import socket
import subprocess
import time
import sys

import anyio
import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from streamlit.testing.v1 import AppTest

from x2_research.config_manager import ConfigManager

ROOT = Path(__file__).resolve().parents[1]


def cli(*args, **kwargs):
    return subprocess.run([sys.executable, "-X", "utf8", "-m", "x2_research.cli", *args],
                          capture_output=True, text=True, encoding="utf-8", timeout=40, **kwargs)


@pytest.mark.parametrize("kind", ["business", "content"])
def test_cli_and_json_input(tmp_path, kind):
    data = {"task_type": kind, "limit": 1}
    path = tmp_path / "input.json"
    path.write_text(json.dumps(data), encoding="utf-8-sig")
    direct = cli("--mock", kind, "--limit", "1", "--json", cwd=tmp_path)
    run = cli("run", str(path), "--mock", "--json", cwd=tmp_path)
    assert direct.returncode == run.returncode == 0
    assert "Loading offline" in run.stderr
    assert json.loads(direct.stdout)["items"][0]["source_urls"]
    assert json.loads(run.stdout)["manifest"]["result_count"] == 1
    if kind == "content":
        # A legacy console/pipe can decode JSON without losing Japanese text.
        japanese = cli(kind, "--topic", "日本のドローン", "--mock", "--limit", "1", "--json")
        japanese.stdout.encode("ascii")
        assert json.loads(japanese.stdout)["items"][0]["topic"] == "日本のドローン"


def test_cli_structured_error_and_status():
    missing = cli("business", "--json")
    assert missing.returncode == 1 and json.loads(missing.stdout)["errors"][0]["code"] == "missing_api_key"
    invalid = cli("business", "--limit", "99", "--json")
    assert invalid.returncode == 1 and json.loads(invalid.stdout)["errors"][0]["code"] == "input_error"
    partial = cli("business", "--mock", "--limit", "10", "--json")
    assert partial.returncode == 2 and json.loads(partial.stdout)["status"] == "partial"


def test_config_save_replace_delete_and_shared_status(monkeypatch):
    manager = ConfigManager()
    key = "fictional-local-test-value"
    manager.update({"GEMINI_API_KEY": key, "HUNTER_API_KEY": "fictional-hunter-test", "GEMINI_MODEL": "gemini-3.8-flash"})
    manager.update({"GEMINI_API_KEY": "fictional-replacement-token"})
    assert key not in manager.path.read_text()
    assert manager.settings().keys["hunter"] == "fictional-hunter-test"
    assert "fictional-replacement-token" not in cli("config", "status", "--json").stdout
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-env-override-token")
    assert manager.status()["services"]["gemini"]["source"] == "environment"
    manager.update({"GEMINI_API_KEY": None})
    monkeypatch.delenv("GEMINI_API_KEY")
    assert not manager.settings().keys["gemini"]
    assert manager.settings().keys["hunter"]


@pytest.mark.parametrize(("option", "extra"), [("1", "\n\n\n1\n\n\n\n"), ("2", "\n\n\n\n1\n0\n\n")])
def test_tui_runs_both_workflows(option, extra):
    choices = f"{option}\n\n\n{extra}y\nn\n0\n"
    result = cli("menu", input=choices)
    assert result.returncode == 0
    assert "X2 Research Engine" in result.stdout
    assert "Status: success; 1 records" in result.stdout


def test_streamlit_two_forms_and_shared_config(monkeypatch):
    manager = ConfigManager()
    manager.update({"GEMINI_API_KEY": "fictional-streamlit-secret"})
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=12).run()

    assert app.radio(key="section").label == "功能"
    assert "日本 (JP)" in app.selectbox(key="business-country-list").options
    assert "美国 (US)" in app.selectbox(key="business-country-list").options
    app.sidebar.radio(key="ui-language").set_value("English").run()
    assert app.radio(key="section").label == "Section"
    for section in ("business", "content"):
        app.radio(key="section").set_value(section).run()
        assert app.radio(key=f"{section}-mode").options == ["Mock Mode"]
        assert any("To run a live search" in info.value for info in app.info)
        assert app.checkbox(key=f"{section}-only-new").value is True
        if section == "business":
            app.selectbox(key="business-country-list").set_value("other").run()
            next(field for field in app.text_input if field.label == "Two-letter ISO code").set_value("AU")
        next(button for button in app.button if button.label == "Run Research").click().run()
        assert not app.exception
        assert len(app.dataframe) == 2
        assert not app.multiselect
        assert any("Actual HTTP attempts" in entry.value and "Tavily 0" in entry.value for entry in app.caption)
        assert set(app.dataframe[0].value["Tool"]) == {"Python"}
        assert any("new results only" in element.value for element in app.text)
        assert any("Kept" in element.value and "of up to 10 results" in element.value for element in app.markdown)
        assert not {"website", "url", "source_urls"} & set(app.dataframe[1].value.columns)
        assert any("placeholders" in info.value for info in app.info)
        if section == "business":
            assert set(app.dataframe[1].value["country"]) == {"AU"}
    app.radio(key="section").set_value("results").run()
    assert not app.exception
    assert any("Actual HTTP attempts" in entry.value and "Tavily 0" in entry.value for entry in app.caption)
    app.radio(key="section").set_value("config").run()
    assert not app.exception
    statuses = app.dataframe[0].value
    assert "fictional-streamlit-secret" not in str(statuses)
    assert statuses.loc[statuses["Service"] == "Google Gemini", "Configuration"].iloc[0] == "Configured"
    app.radio(key="section").set_value("integrations").run()
    assert not app.exception
    assert any("dealers.json" in element.value for element in app.markdown)


def test_streamlit_live_only_deployment(monkeypatch):
    monkeypatch.setenv("X2_STREAMLIT_LIVE_ONLY", "1")
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=12).run()
    assert not app.exception
    assert not app.button
    assert any("云端 API Key 尚未配齐" in info.value for info in app.info)

    ConfigManager().update({"TAVILY_API_KEY": "fictional-tavily", "GEMINI_API_KEY": "fictional-gemini"})
    app.run()
    assert not app.exception
    assert app.radio(key="business-mode").options == ["实查模式"]
    assert app.radio(key="business-mode").value == "live"


def test_streamlit_explains_candidate_review_limit():
    app = AppTest.from_string("""
from x2_research.core.context import CandidateUpdate
from x2_research.web import show_candidate_table

event = CandidateUpdate("dealer.example", "Dealer", "pending", "candidate_limit", 31, 30)
show_candidate_table({event.key: event}, lambda en, zh: zh)
""").run()
    row = app.dataframe[0].value.iloc[0]
    assert row["状态"] == "未核验"
    assert row["原因"] == "排在第 31 位，本轮只安排前 30 个候选核验。"
    assert any("排除 0 · 未核验 1" in entry.value for entry in app.caption)


def test_saved_dealer_archive_labels_new_previous_and_rejected():
    from datetime import timedelta
    from uuid import uuid4

    from x2_research.core.export import export
    from x2_research.schemas import BusinessRequest, Dealer, DealerObservation, DealerResult, utcnow

    now = utcnow()
    request = BusinessRequest()
    output_dir = ConfigManager().settings().output_dir

    def save(host, name, collected, observations=(), country="JP"):
        dealer = Dealer(company_id=uuid4(), name=name, country=country, website=f"https://{host}.example/",
                        business_type="dealer", source_urls=[f"https://{host}.example/"], collected_at=collected)
        result = DealerResult(job_id=uuid4(), task_type="business", status="success",
                              collected_at=collected, items=[dealer], stats={"result_count": 1})
        result._dealer_observations = list(observations)
        export(output_dir, request.model_copy(update={"country": country}), result)

    save("prior", "Earlier FPV", now - timedelta(days=1))
    save("prior", "US FPV", now - timedelta(days=1), country="US")
    save("new", "New FPV", now, [
        DealerObservation(domain="invalid.example", label="invalid.example", outcome="excluded",
                          reason="not_a_seller", observed_at=now),
        DealerObservation(domain="pending.example", label="pending.example", outcome="pending",
                          reason="candidate_limit", observed_at=now),
    ])
    app = AppTest.from_file(str(ROOT / "app.py"))
    app.run()
    assert not app.exception
    assert app.radio(key="section").value == "business"
    data = app.dataframe[0]
    assert list(data.value["group"]) == ["绿色 · 最近一轮首次确认", "蓝色 · 此前已确认", "蓝色 · 此前已确认",
                                         "黄色 · 搜到但未收录", "黄色 · 搜到但未收录"]
    assert list(data.value["name"]) == ["New FPV", "Earlier FPV", "US FPV", "invalid.example", "pending.example"]
    assert list(data.value["number"]) == [1, 2, 3, 4, 5]
    assert set(data.value["record_id"]) == {"D0001", "D0002", "D0003", "D0004", "D0005"}
    assert data.value["link"].str.startswith("https://").all()
    styles = data.proto.arrow_data.styler.styles
    for index, color in enumerate(("#dcfce7", "#dbeafe", "#dbeafe", "#fef3c7")):
        assert any(f"_row{index}_col0" in block and f"background-color: {color}" in block
                   for block in styles.split("}"))
    us_id = data.value.loc[data.value["country"] == "US", "record_id"].iloc[0]
    app.multiselect[0].set_value(["US"]).run()
    filtered = app.dataframe[0].value.iloc[0]
    assert filtered["record_id"] == us_id and filtered["number"] == 1
    app.radio(key="section").set_value("results").run()
    assert not app.exception
    assert app.dataframe[0].value["name"].tolist() in (["New FPV"], ["Earlier FPV"], ["US FPV"])
    assert app.multiselect(key="dealer-book-countries").value == ["US"]
    assert app.dataframe[-1].value["name"].tolist() == ["US FPV"]
    save("backfill", "Imported FPV", now - timedelta(days=3), country="US")
    reopened = AppTest.from_file(str(ROOT / "app.py")).run()
    assert not reopened.exception
    numbers = reopened.dataframe[0].value.set_index("name")["record_id"]
    assert numbers["US FPV"] == us_id
    assert numbers["Imported FPV"] == "D0006"


def test_content_register_filters_and_archives_web_records(tmp_path):
    from uuid import uuid4

    from x2_research.core.export import export
    from x2_research.dealer_archive import import_local_research
    from x2_research.schemas import Blueprint, Content, ContentObservation, ContentRequest, ContentResult, Moment, utcnow

    now = utcnow()
    output = ConfigManager().settings().output_dir
    def item(title, url, platform, kind):
        return Content(content_id=uuid4(), platform=platform, content_type=kind, title=title,
                       url=url, topic="FPV", collected_at=now, source_urls=[url])

    youtube = item("A video", "https://www.youtube.com/watch?v=video", "youtube", "long_video")
    youtube.analysis_status = "video_analyzed"
    web = item("An article", "https://source.example/", "web", "article")
    web.description = "The article explains how to choose a first FPV kit."
    result = ContentResult(job_id=uuid4(), task_type="content", status="success", collected_at=now,
                           items=[youtube, web], stats={"result_count": 2})
    result._briefs = [Blueprint(content_id=youtube.content_id, url=youtube.url, topic="FPV",
                                analysis_status="video_analyzed", audio_style="Drums and rotor noise",
                                key_moments=[Moment(timestamp="00:01", observation="Close-up of a rotor.")])]
    result._content_observations = [ContentObservation(url="https://candidate.example/", label="Candidate",
                                                        observed_at=now, outcome="pending", reason="candidate_limit")]
    export(output, ContentRequest(platform="all", topic="FPV"), result)
    assert import_local_research(output, tmp_path / "archive") == 1
    archived = ContentResult.model_validate_json((tmp_path / "archive" / str(result.job_id) / "content.json").read_bytes())
    assert [row.title for row in archived.items] == ["An article"]

    app = AppTest.from_file(str(ROOT / "app.py"))
    app.query_params["records"] = "content"
    app.run()
    assert not app.exception
    assert app.radio(key="register-record-type").value == "content"
    assert app.dataframe[0].value["name"].tolist() == ["A video", "An article", "Candidate"]
    assert app.dataframe[0].value["record_id"].tolist() == ["C0001", "C0002", "C0003"]
    assert "Drums and rotor noise" in [entry.value for entry in app.text]
    assert "00:01\nClose-up of a rotor." in [entry.value for entry in app.text]
    app.multiselect(key="content-book-platforms").set_value(["web"]).run()
    assert web.description in [entry.value for entry in app.text]
    app.multiselect(key="content-book-status").set_value(["invalid"]).run()
    assert app.dataframe[0].value["name"].tolist() == ["Candidate"]
    assert app.dataframe[0].value["record_id"].tolist() == ["C0003"]
    assert "核验名额" in app.dataframe[0].value["reason"].iloc[0]


def test_public_cloud_archive_loads_without_recovery_code(monkeypatch):
    from uuid import uuid4

    from x2_research.core.export import export
    from x2_research.dealer_archive import DealerArchive
    from x2_research.schemas import BusinessRequest, Dealer, DealerResult, utcnow

    monkeypatch.setenv("X2_STREAMLIT_LIVE_ONLY", "1")
    monkeypatch.setenv("X2_DEALER_ARCHIVE_REPO", "test/archive")
    monkeypatch.setenv("X2_DEALER_ARCHIVE_SSH_KEY", "test-key")
    monkeypatch.setattr(DealerArchive, "open", lambda self: None)
    root = ConfigManager().settings().output_dir / "research-archive" / "jobs"
    stamp = utcnow()
    dealer = Dealer(company_id=uuid4(), name="Public FPV supplier", country="JP", website="https://shop.example/",
                    business_type="dealer", source_urls=["https://shop.example/"], collected_at=stamp)
    export(root, BusinessRequest(), DealerResult(job_id=uuid4(), task_type="business", status="success",
                                                 collected_at=stamp, items=[dealer]))
    app = AppTest.from_file(str(ROOT / "app.py")).run()
    assert not app.exception
    assert app.dataframe[0].value["name"].tolist() == [dealer.name]
    assert not app.sidebar.text_input
    app.radio(key="section").set_value("results").run()
    assert app.dataframe[0].value["name"].tolist() == [dealer.name]


def test_recent_content_transfer_checks_signature_and_deduplicates(tmp_path):
    from uuid import uuid4

    from x2_research.archive_transfer import import_recent_content, recent_content_transfer
    from x2_research.core.export import export
    from x2_research.schemas import ContentRequest, ContentResult, utcnow

    source, destination = tmp_path / "source", tmp_path / "destination"
    export(source, ContentRequest(), ContentResult(job_id=uuid4(), task_type="content", status="success",
                                                    collected_at=utcnow(), items=[]))
    transfer = recent_content_transfer(source, "test-key")
    with pytest.raises(ValueError, match="signature"):
        import_recent_content(transfer + b" ", destination, "test-key")
    assert import_recent_content(transfer, destination, "test-key") == 1
    assert import_recent_content(transfer, destination, "test-key") == 0


def test_streamlit_explains_empty_dealer_search_and_can_include_history(monkeypatch, tmp_path):
    from uuid import uuid4

    from x2_research import web
    from x2_research.core.export import export
    from x2_research.schemas import BusinessRequest, DealerResult, utcnow

    monkeypatch.setenv("X2_STREAMLIT_LIVE_ONLY", "1")
    ConfigManager().update({"TAVILY_API_KEY": "fictional-tavily", "GEMINI_API_KEY": "fictional-gemini"})
    requests = []

    def run_fixture(params, **options):
        request = BusinessRequest.model_validate(params)
        requests.append(request)
        stats = {"requested_count": request.limit, "result_count": 0}
        if request.only_new:
            stats.update(discovery_outcome="no_new_results", candidate_states={"excluded": 3},
                         candidate_reasons={"missing_sales_evidence": 3})
        result = DealerResult(job_id=uuid4(), task_type="business", status="success",
                              collected_at=utcnow(), items=[], stats=stats)
        export(options["output_dir"] or tmp_path, request, result)
        return result

    monkeypatch.setattr(web, "run_research", run_fixture)
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=12).run()
    next(button for button in app.button if button.label == "开始检索").click().run()
    assert any("3 个 · 来源网页缺少销售所查产品的证据" in entry.value for entry in app.markdown)
    next(button for button in app.button if button.label == "包含历史结果，用同样条件再查").click().run()
    assert not app.exception
    assert len(requests) == 2
    assert requests[1] == requests[0].model_copy(update={"only_new": False})
    assert not app.checkbox(key="business-only-new").value


def test_mcp_stdio_tools_actual_protocol(tmp_path):
    async def probe():
        params = StdioServerParameters(command=sys.executable, args=[
            "-m", "x2_research.mcp_server", "--output-dir", str(tmp_path / "mcp-output")])
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert {tool.name for tool in tools.tools} == {"find_distributors", "discover_content", "run_research"}
                answer = await session.call_tool("run_research", {
                    "request": {"task_type": "search", "question": "example"}, "mock": True})
                assert not answer.isError
                data = answer.structuredContent
                data = data.get("result", data)
                assert data["answer"] and data["sources"] and "output_dir" not in data
                for name, kind in (("find_distributors", "business"), ("discover_content", "content"),
                                   ("run_research", "content")):
                    reply = await session.call_tool(name, {"request": {"task_type": kind, "limit": 1}, "mock": True})
                    assert not reply.isError
                    data = reply.structuredContent
                    if "result" in data:
                        data = data["result"]
                    assert data["is_mock"] and data["status"] == "success"
                    assert data["items"] and "output_dir" not in data
    anyio.run(probe)


def test_mcp_streamable_http_loopback(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    root = f"http://127.0.0.1:{port}"
    process = subprocess.Popen([
        sys.executable, "-m", "x2_research.mcp_server", "--transport", "streamable-http",
        "--port", str(port), "--output-dir", str(tmp_path / "http-output"),
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    async def call():
        async with streamable_http_client(root + "/mcp") as (read, write, get_session_id):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool("find_distributors", {
                    "request": {"country": "JP", "limit": 1}, "mock": True,
                })
                assert not result.isError and result.structuredContent["manifest"]["result_count"] == 1

    try:
        deadline = time.monotonic() + 12
        while True:
            try:
                response = httpx.get(root + "/mcp", timeout=1)
                if response.status_code < 500:
                    break
            except httpx.HTTPError:
                pass
            if process.poll() is not None or time.monotonic() >= deadline:
                pytest.fail("MCP HTTP server did not start")
            time.sleep(0.2)
        anyio.run(call)
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)
