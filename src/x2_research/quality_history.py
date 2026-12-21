"""Local, per-job copy of the latest completed quality review."""
import json
from pathlib import Path
from uuid import UUID, uuid4

from .audit import Report


def path_for(root: Path, job):
    folder = root / "quality"
    if not folder.resolve().is_relative_to(root.resolve()):
        raise ValueError("invalid directory")
    return folder / (str(UUID(job)) + ".json")


def save(root, report):
    parsed = Report.model_validate(report)
    if parsed.is_mock:
        raise ValueError("sample")
    path = path_for(root, report["job"])
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(f".{uuid4()}.tmp")
    try:
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def load(root, job, question):
    try:
        path = path_for(root, job)
        if path.is_symlink() or not path.is_file():
            return None
        report = json.loads(path.read_bytes())
        item = Report.model_validate(report)
        if (not item.is_mock and item.question == question and report["job"] == job
                and report["quality"]["version"] == "quality-v1"):
            return report
    except (KeyError, ValueError, TypeError, OSError):
        pass
    return None
