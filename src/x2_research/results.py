import json
from pathlib import Path
from uuid import UUID

from .core.clean import parse_date
from .schemas import Manifest


def manifests(output_dir):
    root = Path(output_dir)
    if not root.is_dir():
        return []
    records = []
    for directory in root.iterdir():
        try:
            UUID(directory.name)
            if not directory.is_dir() or directory.is_symlink():
                continue
            data = Manifest.model_validate_json((directory / "manifest.json").read_bytes())
            if str(data.job_id) == directory.name:
                records.append((directory, data))
        except (ValueError, OSError):
            continue
    return sorted(records, key=lambda row: row[0].stat().st_mtime, reverse=True)


def artifact(directory, relative):
    path = directory / relative
    if path.resolve().parent != directory.resolve() or path.name != relative:
        raise ValueError("Output artifact must be a file in the job directory.")
    return path


def read_items(path):
    return json.loads(path.read_text(encoding="utf-8"))["items"]


def result_timestamp(record):
    directory, manifest = record
    filename = "dealers.json" if manifest.task_type == "business" else "content.json"
    try:
        data = json.loads(artifact(directory, manifest.files[filename]).read_text(encoding="utf-8"))
        if collected := parse_date(data.get("collected_at")):
            return collected.timestamp()
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    return directory.stat().st_mtime


def read_optional_items(directory, manifest, filename, model):
    if filename in manifest.files:
        try:
            return [model.model_validate(item) for item in read_items(artifact(directory, manifest.files[filename]))]
        except (KeyError, ValueError, TypeError, OSError):
            pass
    return []
