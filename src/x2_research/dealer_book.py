from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

from .core.clean import domain, normalize_url, stable_id
from .history import REJECTION_REASONS
from .results import artifact, manifests, read_optional_items
from .schemas import BusinessRequest, Dealer, DealerActivity, DealerObservation, DealerResult


@dataclass
class DealerBookEntry:
    record_id: UUID
    country: str
    label: str
    url: str
    first_job_id: UUID
    dealer: Dealer | None = None
    activity: DealerActivity | None = None
    rejection: DealerObservation | None = None


def dealer_record_id(country, host):
    return stable_id(f"dealer:{country}:{host}")


def dealer_book(roots):
    jobs = {}
    for root in roots:
        for directory, manifest in manifests(root):
            if manifest.is_mock or manifest.task_type != "business" or manifest.job_id in jobs:
                continue
            try:
                request = BusinessRequest.model_validate_json(artifact(directory, manifest.files["request.json"]).read_bytes())
                result = DealerResult.model_validate_json(artifact(directory, manifest.files["dealers.json"]).read_bytes())
            except (KeyError, ValueError, OSError):
                continue
            if result.job_id == manifest.job_id and not result.is_mock:
                jobs[result.job_id] = (directory, manifest, request, result)

    indexed = {}
    latest_job_id = None
    for directory, manifest, request, result in sorted(jobs.values(), key=lambda item: (item[3].collected_at, item[3].job_id)):
        if result.status in {"success", "partial"}:
            latest_job_id = result.job_id
        activities = {item.company_id: item for item in read_optional_items(
            directory, manifest, "dealer_activity.json", DealerActivity,
        )}
        for item in result.items:
            website = normalize_url(item.website)
            if not website:
                continue
            record_id = dealer_record_id(item.country, domain(website))
            prior = indexed.get(record_id)
            first_job = prior.first_job_id if prior and prior.dealer else result.job_id
            if prior and prior.dealer and prior.dealer.collected_at > item.collected_at:
                continue
            activity = activities.get(item.company_id) or (prior.activity if prior else None)
            indexed[record_id] = DealerBookEntry(record_id, item.country, item.name, website,
                                                 first_job, dealer=item, activity=activity)
        for item in read_optional_items(directory, manifest, "dealer_candidates.json", DealerObservation):
            if item.outcome != "excluded" or item.reason not in REJECTION_REASONS:
                continue
            url = normalize_url(f"https://{item.domain}/")
            if not url or urlsplit(url).path != "/" or domain(url) != item.domain:
                continue
            record_id = dealer_record_id(request.country, item.domain)
            if record_id in indexed and indexed[record_id].dealer:
                continue
            indexed[record_id] = DealerBookEntry(record_id, request.country, item.label, url,
                                                 result.job_id, rejection=item)
    return list(indexed.values()), latest_job_id
