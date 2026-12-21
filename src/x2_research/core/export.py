import csv
import json
from pathlib import Path

from ..schemas import BriefResult, Content, Dealer, Manifest


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def csv_value(value):
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        # Prevent spreadsheet formula execution on untrusted internet-sourced text.
        return "'" + value
    return value


def write_csv(path, model, items):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(model.model_fields))
        writer.writeheader()
        for item in items:
            writer.writerow({k: csv_value(v) for k, v in item.model_dump(mode="json").items()})


def export(root: Path, request, result):
    directory = root / str(result.job_id)
    directory.mkdir(parents=True, exist_ok=False)
    base, model = ("dealers", Dealer) if result.task_type == "business" else ("content", Content)
    write_json(directory / "request.json", request.model_dump(mode="json", exclude_none=True))
    write_json(directory / f"{base}.json", result.model_dump(mode="json"))
    write_csv(directory / f"{base}.csv", model, result.items)
    names = ["request.json", f"{base}.json", f"{base}.csv"]
    if base == "content":
        brief_data = result.model_dump(mode="python", exclude={"items"})
        briefs = BriefResult(**brief_data, items=result._briefs)
        write_json(directory / "briefs.json", briefs.model_dump(mode="json"))
        names.append("briefs.json")
        if result._content_queue:
            write_json(directory / "content_queue.json", {
                "job_id": str(result.job_id),
                "items": [item.model_dump(mode="json") for item in result._content_queue],
            })
            names.append("content_queue.json")
    elif result.items and not result.is_mock:
        write_json(directory / "dealer_activity.json", {
            "job_id": str(result.job_id),
            "items": [activity.model_dump(mode="json") for activity in result._dealer_activity],
        })
        names.append("dealer_activity.json")
    if result._sales_evidence:
        write_json(directory / "sales_evidence.json", {
            "job_id": str(result.job_id), "items": result._sales_evidence,
        })
        names.append("sales_evidence.json")
    if result._dealer_observations:
        write_json(directory / "dealer_candidates.json", {
            "job_id": str(result.job_id),
            "items": [item.model_dump(mode="json") for item in result._dealer_observations],
        })
        names.append("dealer_candidates.json")
    if result._content_observations:
        write_json(directory / "content_candidates.json", {
            "job_id": str(result.job_id),
            "items": [item.model_dump(mode="json") for item in result._content_observations],
        })
        names.append("content_candidates.json")
    if result._trace:
        write_json(directory / "research_trace.json", {
            "job_id": str(result.job_id),
            "items": [entry.model_dump(mode="json") for entry in result._trace],
        })
        names.append("research_trace.json")
    names.append("manifest.json")
    manifest = Manifest(
        job_id=result.job_id, task_type=result.task_type, status=result.status,
        result_count=len(result.items), files={name: name for name in names},
        is_mock=result.is_mock, errors=result.errors,
    )
    write_json(directory / "manifest.json", manifest.model_dump(mode="json"))
    result._output_dir = str(directory)
    result._manifest = manifest
