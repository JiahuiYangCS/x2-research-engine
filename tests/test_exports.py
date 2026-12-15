import json
from pathlib import Path

import pytest

from x2_research import run_research
from x2_research.core.export import csv_value
from x2_research.schemas import BriefResult, ContentResult, DealerResult, Manifest


@pytest.mark.parametrize("kind, base, schema", [("business", "dealers", DealerResult), ("content", "content", ContentResult)])
def test_validated_bundle(tmp_path, kind, base, schema):
    result = run_research({"task_type": kind, "limit": 1}, mock=True)
    path = Path(result.output_dir)
    assert path.parent == tmp_path / "OUTPUT"
    manifest = Manifest.model_validate_json((path / "manifest.json").read_bytes())
    assert set(manifest.files.values()) == {file.name for file in path.iterdir()}
    assert all(not Path(file).is_absolute() for file in manifest.files.values())
    assert schema.model_validate_json((path / f"{base}.json").read_bytes()).is_mock
    assert (path / f"{base}.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    trace = json.loads((path / "research_trace.json").read_text(encoding="utf-8"))
    assert trace["job_id"] == str(result.job_id)
    assert all(item["provider"] is None for item in trace["items"])
    assert trace["items"][-1]["action"] == "Writing validated output files"
    if kind == "content":
        briefs = BriefResult.model_validate_json((path / "briefs.json").read_bytes())
        assert briefs.job_id == result.job_id
        assert briefs.items[0].content_id == result.items[0].content_id
    assert run_research({"task_type": kind, "limit": 1}, mock=True).job_id != result.job_id


def test_redaction_on_output(tmp_path, monkeypatch):
    key = "synthetic-secret-fixture-123456789"
    monkeypatch.setenv("YOUTUBE_API_KEY", key)
    result = run_research({"task_type": "content", "notes": key, "limit": 1}, mock=True)
    for path in Path(result.output_dir).iterdir():
        assert key not in path.read_text(encoding="utf-8-sig")
    assert key not in json.dumps(result.payload())
    assert csv_value("  =2+2").startswith("'")
    assert csv_value("+05012345").startswith("'")


def test_missing_keys_are_live_failures():
    result = run_research({"task_type": "business"})
    assert result.status == "failed" and result.items == [] and not result.is_mock
    assert {record.provider for record in result.errors} == {"tavily", "gemini"}
    assert result._manifest.status == "failed"


def test_cancelled_retains_result(monkeypatch):
    def progress(message):
        if message.startswith("Loading"):
            raise KeyboardInterrupt
    result = run_research({"task_type": "content"}, mock=True, progress=progress)
    assert result.status == "cancelled"
    assert result._manifest.status == "cancelled"
