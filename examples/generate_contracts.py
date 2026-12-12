"""Regenerate the checked-in schemas and demo envelopes from the Python models."""
from pathlib import Path
from tempfile import TemporaryDirectory

from x2_research import run_research
from x2_research.core.export import write_json
from x2_research.schemas import REQUEST, BriefResult, ContentResult, DealerResult, Manifest, ResearchResult

ROOT = Path(__file__).resolve().parents[1]
(ROOT / "schemas").mkdir(exist_ok=True)
for name, model in {
    "research_request": REQUEST, "research_result": ResearchResult, "manifest": Manifest,
    "dealers": DealerResult, "content": ContentResult, "briefs": BriefResult,
}.items():
    schema = model.json_schema() if name == "research_request" else model.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    write_json(ROOT / "schemas" / f"{name}.schema.json", schema)

with TemporaryDirectory() as scratch:
    for kind, extra, filenames in [
        ("business", {}, ("dealers",)),
        ("content", {"platform": "all"}, ("content", "briefs")),
    ]:
        result = run_research({"task_type": kind, "limit": 2, **extra}, mock=True, output_dir=scratch)
        for name in filenames:
            source = Path(result.output_dir) / f"{name}.json"
            (ROOT / "examples" / f"{name}_sample.json").write_bytes(source.read_bytes())
