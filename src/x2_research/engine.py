from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from .config import Settings
from .core.clean import normalize_url
from .core.context import ResearchContext
from .core.export import export
from .core.http import ProviderError
from .core.locking import LockBusy
from .core.trace import ResearchTrace
from .history import collection_lock, load_history
from .schemas import (
    REQUEST, BusinessRequest, ContentObservation, ContentRequest, ContentResult, DealerObservation, DealerResult,
    JobError, utcnow,
)
from .workflows import business, content, mock as demo


def run_research(request, *, output_dir=None, mock=False, config=None, progress=None, candidates=None, trace=None,
                 archive_dir=None):
    """Validate a request, run one bounded job and export its records."""
    request = REQUEST.validate_python(request)
    timeline = ResearchTrace(observer=trace)

    def notify(message):
        timeline.add(message)
        if progress is not None:
            progress(message)

    if request.task_type == "search":
        from .workflows.general import execute
        return execute(request, config, output_dir, mock, notify, timeline)

    with ExitStack() as stack:
        return _execute(request, output_dir, mock, config, notify, stack, candidates, timeline, archive_dir)


def _execute(req, output_dir, mock, config, notify, stack, candidates, timeline, archive_dir):
    stamp = utcnow()
    notes, items, briefs, dealer_activity = [], [], [], []
    sales_evidence = []
    stats = {"requested_count": req.limit}
    status, settings, history = None, None, None
    observations, content_observations, content_queue = [], [], []
    try:
        settings = Settings.load(config, output_dir)
        # Avoid including configured credentials even if accidentally pasted into notes.
        req = REQUEST.validate_python(settings.redact(req.model_dump(mode="json")))
        if req.only_new or (req.task_type == "business" and not mock):
            stack.enter_context(collection_lock(settings.output_dir, req, mock))
            notify("Checking previous output bundles" if req.only_new else "Loading verified businesses from saved jobs")
            history = load_history(settings.output_dir, req, mock, stamp, archive_dir=archive_dir)
            notify(f"Previous completed tasks in this scope: {history.previous_runs}")
        if mock:
            items, briefs = demo.run(req, stamp, notify, history)
        else:
            ctx = ResearchContext(settings, stamp, notify, history, candidates, timeline)
            items, briefs, notes, dealer_activity = ctx.items, ctx.briefs, ctx.errors, ctx.dealer_activity
            content_queue = ctx.content_queue
            sales_evidence = ctx.sales_evidence
            try:
                (business.workflow if req.task_type == "business" else content.workflow)(req, ctx)
            finally:
                ctx.close()
                stats.update(ctx.stats, provider_attempts=dict(ctx.budget.attempts))
                stats.update(ctx.candidate_stats())
                stats.update(ctx.search_stats(req.task_type))
                if req.task_type == "business":
                    observations = [
                        DealerObservation(domain=host, label=ctx.candidate_labels[host], outcome=outcome,
                                          reason=reason, observed_at=stamp)
                        for host, (outcome, reason) in ctx.candidate_outcomes.items()
                    ]
                else:
                    content_observations = [
                        ContentObservation(url=url, label=ctx.candidate_labels[key], outcome=outcome,
                                           reason=reason, observed_at=stamp)
                        for key, (outcome, reason) in ctx.candidate_outcomes.items()
                        if (url := normalize_url(key))
                    ]
    except LockBusy:
        notes.append(JobError(code="collection_busy", message="Another research job is active for this collection. Retry after it finishes."))
    except KeyboardInterrupt:
        status = "cancelled"
        notes.append(JobError(code="cancelled", message="Task interrupted. Completed records were retained."))
    except ValueError as exc:
        if settings is None:
            notes.append(JobError(code="invalid_configuration", message=str(exc)))
        else:
            notes.append(JobError(code="invalid_provider_data", message="Unable to use part of the provider response."))
    except ProviderError as exc:
        notes.append(exc.detail)
    except (OSError, TypeError, AttributeError, KeyError):
        notes.append(JobError(code="processing_error", message="A provider or local operation failed."))

    if req.only_new:
        if history:
            stats.update(history_runs=history.previous_runs, skipped_seen=len(history.skipped))
        if not notes and not items:
            status = "success"
            stats["discovery_outcome"] = "no_new_results"
        elif items:
            stats["discovery_outcome"] = "new_results"
    elif not items and not notes:
        notes.append(JobError(code="no_results", message="No eligible records were found."))
    elif items and len(items) < req.limit:
        notes.append(JobError(code="insufficient_results", message=f"Found {len(items)} of {req.limit} requested records."))
    if status is None:
        status = "partial" if items and notes else "success" if items else "failed"
    youtube_dates = [item.collected_at for item in items + content_queue if getattr(item, "platform", None) == "youtube"]
    if not mock and youtube_dates:
        stats["youtube_refresh_or_delete_by"] = (min(youtube_dates) + timedelta(days=30)).isoformat()
    stats["result_count"] = len(items)
    cls = DealerResult if req.task_type == "business" else ContentResult

    def clean_model(model):
        if settings is None:
            return model
        return type(model).model_validate(settings.redact(model.model_dump(mode="json")))

    result = cls(
        job_id=uuid4(), task_type=req.task_type, status=status, collected_at=stamp, is_mock=mock,
        items=[clean_model(item) for item in items], errors=notes, stats=stats,
    )
    result._briefs = [clean_model(brief) for brief in briefs]
    result._dealer_activity = [clean_model(activity) for activity in dealer_activity]
    result._dealer_observations = [clean_model(item) for item in observations]
    result._content_observations = [clean_model(item) for item in content_observations]
    result._content_queue = [clean_model(item) for item in content_queue]
    for entry in timeline.entries:
        if entry.status == "running":
            timeline.finish(entry, "interrupted")
    result._trace = timeline.entries
    if sales_evidence:
        result._sales_evidence = settings.redact(sales_evidence)
    if settings:
        try:
            notify("Writing validated output files")
            export(settings.output_dir, req, result)
        except OSError:
            result.status = "partial" if items else "failed"
            result.errors.append(JobError(code="output_error", message="Unable to write the complete output bundle."))
    return result


def research_business(request: BusinessRequest, **options):
    if not isinstance(request, BusinessRequest):
        request = BusinessRequest.model_validate(request)
    return run_research(request, **options)


def research_content(request: ContentRequest, **options):
    if not isinstance(request, ContentRequest):
        request = ContentRequest.model_validate(request)
    return run_research(request, **options)


def run_file(path, **options):
    request = REQUEST.validate_json(Path(path).read_bytes().removeprefix(b"\xef\xbb\xbf"))
    return run_research(request, **options)
