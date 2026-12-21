import hmac
import json
import tempfile
from datetime import timedelta
from pathlib import Path

from .core.export import export
from .core.locking import file_lock
from .results import live_research_bundles, read_optional_items
from .schemas import Blueprint, Content, ContentObservation, ContentRequest, ContentResult, ResearchTraceEntry, utcnow


CONTENT_RETENTION = timedelta(days=30)
MAX_TRANSFER_BYTES = 2_000_000


def transfer_signature(payload, secret):
    return hmac.digest(secret.encode(), b"x2-recent-content-import-v1\0" + payload, "sha256").hex().encode("ascii")


def recent_content_transfer(root, secret):
    jobs = []
    cutoff = utcnow() - CONTENT_RETENTION
    for directory, manifest, request, result in live_research_bundles((root,), "content"):
        if request.platform == "web" or result.collected_at <= cutoff:
            continue
        jobs.append({
            "request": request.model_dump(mode="json"), "result": result.model_dump(mode="json"),
            "briefs": [item.model_dump(mode="json") for item in read_optional_items(directory, manifest, "briefs.json", Blueprint)],
            "candidates": [item.model_dump(mode="json") for item in read_optional_items(
                directory, manifest, "content_candidates.json", ContentObservation,
            )],
            "queue": [item.model_dump(mode="json") for item in read_optional_items(directory, manifest, "content_queue.json", Content)],
            "trace": [item.model_dump(mode="json") for item in read_optional_items(
                directory, manifest, "research_trace.json", ResearchTraceEntry,
            )],
        })
    payload = json.dumps(jobs, ensure_ascii=False).encode("utf-8")
    return transfer_signature(payload, secret) + b"\n" + payload


def import_recent_content(raw, destination, secret):
    if len(raw) > MAX_TRANSFER_BYTES:
        raise ValueError("Research transfer is too large.")
    signature, _, payload = raw.partition(b"\n")
    if not hmac.compare_digest(signature, transfer_signature(payload, secret)):
        raise ValueError("Invalid research transfer signature.")
    jobs = []
    cutoff = utcnow() - CONTENT_RETENTION
    for job in json.loads(payload):
        request = ContentRequest.model_validate(job["request"])
        result = ContentResult.model_validate(job["result"])
        if request.platform == "web" or result.is_mock or result.collected_at <= cutoff:
            continue
        result._briefs = [Blueprint.model_validate(item) for item in job["briefs"]]
        result._content_observations = [ContentObservation.model_validate(item) for item in job["candidates"]]
        result._content_queue = [Content.model_validate(item) for item in job["queue"]]
        result._trace = [ResearchTraceEntry.model_validate(item) for item in job["trace"]]
        jobs.append((request, result))
    imported = 0
    destination.mkdir(parents=True, exist_ok=True)
    with file_lock(destination / ".recent-content-import.lock"):
        for request, result in jobs:
            name = str(result.job_id)
            target = destination / name
            if target.exists():
                continue
            with tempfile.TemporaryDirectory(prefix=".import-", dir=destination) as folder:
                export(Path(folder), request, result)
                (Path(folder) / name).rename(target)
            imported += 1
    return imported
