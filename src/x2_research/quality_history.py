"""Keep each finished audit and a per-job latest copy in the selected record root."""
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
    stamp = report["results"][0].get("verified_at")
    if stamp:
        from datetime import datetime
        instant = datetime.fromisoformat(stamp).strftime("%Y%m%dT%H%M%S%f")
        runs = path.parent / "runs"
        if runs.is_symlink() or not runs.resolve().is_relative_to(root.resolve()):
            raise ValueError("invalid directory")
        _write(runs / f"{instant}-{path.name}", report)
    _write(path, report)


def _write(path, report):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(f".{uuid4()}.tmp")
    try:
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def entries(root):
    """Include legacy reports and deduplicate the latest copy of each run."""
    seen = set()
    for folder in (root / "quality" / "runs", root / "quality"):
        for path in folder.glob("*.json"):
            try:
                if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                    continue
                data = json.loads(path.read_bytes())
                report = Report.model_validate(data)
                if report.is_mock or data["quality"]["version"] != "quality-v1":
                    continue
                key = (str(UUID(data["job"])), data["results"][0]["verified_at"])
                if not path.name.endswith(key[0] + ".json") or key in seen:
                    continue
                if not (data["labels"] and data["quality"]["arms"] and data["counts"]):
                    continue
                seen.add(key)
                yield data
            except (KeyError, AttributeError, IndexError, ValueError, TypeError, OSError):
                continue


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
