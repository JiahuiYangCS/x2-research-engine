from dataclasses import dataclass, field
from urllib.parse import urlsplit
from uuid import UUID

from .core.clean import domain, normalize_url, stable_id
from .results import live_research_bundles, read_optional_items
from .schemas import Dealer, DealerActivity, DealerObservation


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
    industries: set[str] = field(default_factory=set)


def dealer_record_id(country, host):
    return stable_id(f"dealer:{country}:{host}")


def dealer_book(roots):
    indexed = {}
    latest_job_id = None
    for directory, manifest, request, result in live_research_bundles(roots, "business"):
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
            industries = (prior.industries if prior else set()) | {request.industry}
            first_job = prior.first_job_id if prior and prior.dealer else result.job_id
            if prior and prior.dealer and prior.dealer.collected_at > item.collected_at:
                prior.industries = industries
                continue
            activity = activities.get(item.company_id) or (prior.activity if prior else None)
            indexed[record_id] = DealerBookEntry(record_id, item.country, item.name, website,
                                                 first_job, dealer=item, activity=activity, industries=industries)
        for item in read_optional_items(directory, manifest, "dealer_candidates.json", DealerObservation):
            if item.outcome == "kept" or item.reason in {"history", "duplicate", "reused_history"}:
                continue
            url = normalize_url(f"https://{item.domain}/")
            if not url or urlsplit(url).path != "/" or domain(url) != item.domain:
                continue
            record_id = dealer_record_id(request.country, item.domain)
            prior = indexed.get(record_id)
            industries = (prior.industries if prior else set()) | {request.industry}
            if prior and prior.dealer:
                prior.industries = industries
                continue
            indexed[record_id] = DealerBookEntry(record_id, request.country, item.label, url,
                                                 result.job_id, rejection=item, industries=industries)
    return list(indexed.values()), latest_job_id
